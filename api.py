# api.py
# Este é o servidor Flask que "serve" sua IA para a web.

import os
import io
import time
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from flask import Flask, request, jsonify
from dotenv import load_dotenv
from supabase import create_client, Client

# Importa as funções do seu "cérebro"
from ia_core import processar_pergunta_core, get_units_list, engine, normalize_text 

# Carrega as variáveis de ambiente (DATABASE_URL, SUPABASE_URL, etc.)
load_dotenv()

# --- Configuração do Flask ---
app = Flask(__name__)

# --- Configuração do Supabase ---
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY")
SUPABASE_BUCKET_NAME = os.getenv("SUPABASE_BUCKET_NAME", "graficos") # 'graficos' é um bom padrão

# Validação das chaves
if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
    print("⚠️  AVISO: SUPABASE_URL ou SUPABASE_SERVICE_KEY não definidos no .env")
    print("⚠️  O upload de gráficos irá falhar.")
    supabase: Client = None
else:
    try:
        supabase: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
        print("✅ Conectado ao Supabase Storage.")
    except Exception as e:
        print(f"⚠️ Erro ao conectar ao Supabase: {e}")
        supabase: Client = None

# --- Cache da Lista de Unidades ---
# Carrega a lista de unidades uma vez quando o servidor inicia
print("Carregando lista de unidades do banco...")
try:
    UNITS_LIST = get_units_list(engine)
    print(f"✅ Unidades carregadas: {len(UNITS_LIST)} encontradas.")
except Exception as e:
    print(f"🚨 ERRO FATAL ao carregar unidades: {e}")
    UNITS_LIST = []


def upload_dataframe_as_image(df: pd.DataFrame, title: str, filename: str):
    """
    Gera um gráfico a partir do DataFrame, salva em memória e faz upload ao Supabase.
    Retorna a URL pública.
    """
    if supabase is None:
        print("Upload pulado: Cliente Supabase não inicializado.")
        return None
        
    print(f"Gerando gráfico: {filename}")
    try:
        # 1. Gerar o gráfico em memória
        fig, ax = plt.subplots(figsize=(7, 5), dpi=100)
        df.plot(kind='bar', ax=ax)
        ax.set_title(title)
        ax.set_ylabel("Quantidade")
        ax.grid(axis='y', linestyle='--', alpha=0.6)
        # Rotacionar labels do eixo X se forem muitos
        if len(df.index) > 5:
            plt.xticks(rotation=45, ha='right')
        fig.tight_layout()
        
        # 2. Salvar em um buffer de bytes
        img_io = io.BytesIO()
        fig.savefig(img_io, format='png', bbox_inches='tight')
        img_io.seek(0) # Retorna ao início do "arquivo" em memória
        plt.close(fig) # Fecha a figura para economizar memória

        # 3. Fazer Upload para o Supabase Storage
        # Usamos 'upsert=True' para sobrescrever se o arquivo existir
        print(f"Fazendo upload para Supabase Storage: {SUPABASE_BUCKET_NAME}/{filename}")
        supabase.storage.from_(SUPABASE_BUCKET_NAME).upload(
            file=img_io.getvalue(),
            path=filename,
            file_options={"content-type": "image/png", "upsert": "true"}
        )
        
        # 4. Obter a URL pública
        public_url = supabase.storage.from_(SUPABASE_BUCKET_NAME).get_public_url(filename)
        print(f"✅ Upload concluído. URL: {public_url}")
        return public_url
        
    except Exception as e:
        print(f"⚠️ Erro durante upload do gráfico: {e}")
        plt.close(fig) # Garante que a figura seja fechada em caso de erro
        return None


# --- O Endpoint da API ---
@app.route('/perguntar', methods=['POST'])
def handle_pergunta():
    """
    Este é o endpoint que o Make irá chamar.
    """
    try:
        # 1. Obter a pergunta do JSON enviado pelo Make
        data = request.json
        if not data or 'pergunta' not in data:
            return jsonify({"erro": "Nenhuma 'pergunta' foi fornecida no JSON"}), 400
        
        pergunta = data['pergunta']
        print(f"\n--- Nova Requisição --- \nRecebida pergunta: '{pergunta}'")

        # 2. Processar a pergunta usando o "cérebro"
        # Passamos o 'engine' do sqlalchemy para a função
        resultado_core = processar_pergunta_core(engine, pergunta, UNITS_LIST)
        
        texto_resposta = resultado_core['texto']
        df_grafico = resultado_core['dataframe']
        titulo_grafico = resultado_core['titulo_grafico']
        url_grafico = None

        # 3. Se houver um DataFrame, gerar e fazer upload do gráfico
        if df_grafico is not None and not df_grafico.empty:
            # Criar um nome de arquivo único
            nome_arquivo = f"grafico_{normalize_text(pergunta)[:50]}_{int(time.time())}.png"
            url_grafico = upload_dataframe_as_image(df_grafico, titulo_grafico, nome_arquivo)
        else:
            print("Nenhum DataFrame gerado, gráfico não será enviado.")

        # 4. Responder ao Make
        resposta_final = {
            "texto_resposta": texto_resposta,
            "url_grafico": url_grafico
        }
        print(f"Enviando resposta: {resposta_final}")
        return jsonify(resposta_final)

    except Exception as e:
        print(f"🚨 ERRO GERAL NO ENDPOINT: {e}")
        return jsonify({"erro": f"Erro interno no servidor: {e}"}), 500

# --- Ponto de Partida ---
if __name__ == "__main__":
    # Define a porta. O Render (hospedagem) espera '0.0.0.0'
    port = int(os.getenv("PORT", 5000))
    app.run(host='0.0.0.0', port=port, debug=False) # debug=True é bom para dev, mude para False em produção