# ia_core.py
# Este é o "cérebro" refatorado do seu assistente.
# Ele não contém NENHUM código de interface (Tkinter).

import os
import re
import unicodedata

import pandas as pd
import matplotlib.pyplot as plt

from dotenv import load_dotenv
import sqlalchemy
from sqlalchemy import text

# ========== CONFIG ==========
load_dotenv()
# Usamos a DATABASE_URL do seu arquivo .env 
DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    # Fallback caso .env não carregue, mas o .env é o ideal
    DATABASE_URL = "postgresql://postgres.hluquhsdqhbivrvkywew:%40A412241a@aws-1-sa-east-1.pooler.supabase.com:5432/postgres" [cite: 1]

if not DATABASE_URL:
    raise SystemExit("Defina DATABASE_URL no .env")

TABLE_NAME = "andradina_2024x2025"
UNIT_COLUMN = "ame"

try:
    engine = sqlalchemy.create_engine(DATABASE_URL, future=True)
except Exception as e:
    print(f"Erro ao conectar ao banco: {e}")
    raise

# ---------------- INDICATORS / OCI LIST ----------------
INDICADORES_RESUMO_LOGICAL = [
    ("consultas_medicas", "consultas_medicas_contratadas"),
    ("consultas_nao_medicas", "consultas_nao_medicas_contratadas"),
    ("exames_sadt", "exames_sadt_contratadas"),
    ("cirurgia_ambulatorial_maior", None),
    ("cirurgia_ambulatorial_menor", None),
    ("diagnostico_em_especialidades", None),
    ("convivencia", None)
]

SYN_BASE = {
    "consultas não medicas": "consultas_nao_medicas", "consultas nao medicas": "consultas_nao_medicas",
    "consultas não médicas": "consultas_nao_medicas", "consultas não": "consultas_nao_medicas",
    "consultas medicas": "consultas_medicas", "consultas médicas": "consultas_medicas",
    "consultas": "consultas_medicas", "consulta": "consultas_medicas",
    "exames sadt": "exames_sadt", "exames": "exames_sadt",
    "cirurgias maiores": "cirurgia_ambulatorial_maior", "cirurgias menores": "cirurgia_ambulatorial_menor",
    "diagnostico": "diagnostico_em_especialidades", "diagnóstico": "diagnostico_em_especialidades",
    "oci": "oci", "convivencia": "convivencia", "convivência": "convivencia"
}

OCI_SPECIALTIES = ["oncologia", "cardiologia", "ortopedia", "otorrino", "oftalmo"]

MESES_EXTENSO = {
    "janeiro": "01", "fevereiro": "02", "março": "03", "marco": "03", "abril": "04",
    "maio": "05", "junho": "06", "julho": "07", "agosto": "08",
    "setembro": "09", "outubro": "10", "novembro": "11", "dezembro": "12"
}

TRIMESTRES = {"1": ["01","02","03"], "2": ["04","05","06"], "3": ["07","08","09"], "4": ["10","11","12"]}
SEMESTRES = {"1": ["01","02","03","04","05","06"], "2": ["07","08","09","10","11","12"]}

# -------------- table columns cache --------------
_TABLE_COLUMNS_CACHE = None
def get_table_columns(db_engine):
    global _TABLE_COLUMNS_CACHE
    if _TABLE_COLUMNS_CACHE is not None:
        return _TABLE_COLUMNS_CACHE
    try:
        with db_engine.connect() as conn:
            df = pd.read_sql_query(text(f"SELECT * FROM {TABLE_NAME} LIMIT 1"), conn)
        cols = list(df.columns)
        _TABLE_COLUMNS_CACHE = cols
        return cols
    except Exception:
        try:
            with db_engine.connect() as conn:
                rows = conn.execute(text("""
                    SELECT column_name FROM information_schema.columns
                    WHERE table_name = :t
                """), {"t": TABLE_NAME}).fetchall()
            cols = [r[0] for r in rows]
            _TABLE_COLUMNS_CACHE = cols
            return cols
        except Exception:
            return []

# -------------- utilities --------------
def normalize_text(s: str) -> str:
    if s is None: return ""
    s = str(s).lower().strip()
    s = ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn')
    s = re.sub(r'[^a-z0-9]+', '_', s)
    s = re.sub(r'_+', '_', s).strip('_')
    return s

_META_COLS_NORMALIZED = {normalize_text(UNIT_COLUMN), 'mes', 'mês', 'ano', 'id'}

def resolve_column(candidate: str, db_engine):
    if not candidate: return None
    cols = get_table_columns(db_engine)
    if not cols: return None
    cand_norm = normalize_text(candidate)
    for c in cols:
        if normalize_text(c) == cand_norm and normalize_text(c) not in _META_COLS_NORMALIZED:
            return c
    for c in cols:
        nc = normalize_text(c)
        if (cand_norm in nc or nc in cand_norm) and nc not in _META_COLS_NORMALIZED:
            return c
    cand_tokens = set(cand_norm.split('_'))
    best = None; best_score = 0
    for c in cols:
        nc = normalize_text(c)
        if nc in _META_COLS_NORMALIZED: continue
        tokens = set(nc.split('_'))
        score = len(cand_tokens.intersection(tokens))
        if score > best_score:
            best_score = score; best = c
    if best_score > 0: return best
    return None

# -------------- OCI helpers --------------
def list_oci_columns(db_engine):
    cols = get_table_columns(db_engine)
    return [c for c in cols if normalize_text(c).startswith('oci') and normalize_text(c) not in _META_COLS_NORMALIZED]

def find_oci_specialty_columns(spec: str, db_engine):
    spec_norm = normalize_text(spec)
    cols = get_table_columns(db_engine)
    out = []
    for c in cols:
        nc = normalize_text(c)
        if nc.startswith('oci') and spec_norm in nc:
            out.append(c)
    return out

def find_all_oci_grouped(db_engine, wants_realizadas=True, wants_contratadas=True):
    oci_cols = list_oci_columns(db_engine)
    real_cols = []; contr_cols = []
    for c in oci_cols:
        nc = normalize_text(c)
        if 'real' in nc: real_cols.append(c)
        elif 'contrat' in nc: contr_cols.append(c)
        else:
            real_cols.append(c); contr_cols.append(c)
    real_cols = list(dict.fromkeys(real_cols))
    contr_cols = list(dict.fromkeys(contr_cols))
    return real_cols, contr_cols

# -------------- detect indicator with status --------------
def detect_indicator_with_status(text: str, db_engine):
    t = text.lower(); t_norm = normalize_text(t)
    wants_contratadas = bool(re.search(r'\b(contratad|contrato)\b', t))
    wants_realizadas = bool(re.search(r'\b(realizad|realizacao)\b', t))
    if not wants_contratadas and not wants_realizadas:
        wants_realizadas = True

    keys_sorted = sorted(SYN_BASE.keys(), key=lambda k: -len(k))
    base_key = None
    for k in keys_sorted:
        if k in t:
            base_key = SYN_BASE[k]; break

    candidates = []; human = ""
    if base_key == 'oci':
        human = 'OCI'
        specialty_tokens = re.findall(r'\b(oncologia|cardiologia|ortopedia|otorrino|oftalmo|cardio|oftalmologia)\b', t, flags=re.I)
        if not specialty_tokens:
            m = re.search(r'\boci\s+([a-zA-Zçãõáéíóú\-]+)\b', t)
            if m: specialty_tokens = [m.group(1)]
        
        if specialty_tokens:
            for tok in specialty_tokens:
                cols_spec = find_oci_specialty_columns(tok, db_engine)
                if cols_spec:
                    spec_real = [c for c in cols_spec if 'real' in normalize_text(c)]
                    spec_contr = [c for c in cols_spec if 'contrat' in normalize_text(c)]
                    if wants_realizadas: candidates.extend(spec_real or cols_spec)
                    if wants_contratadas: candidates.extend(spec_contr or cols_spec)
                    break
            candidates = list(dict.fromkeys(candidates))
        else:
            if wants_realizadas: candidates.append('OCI_REAL_ALL')
            if wants_contratadas: candidates.append('OCI_CONTR_ALL')
    else:
        if base_key:
            human = base_key.replace('_',' ')
            if wants_realizadas: candidates.append(base_key + "_realizada")
            if wants_contratadas: candidates.append(base_key + "_contratadas")
        else:
            for k in keys_sorted:
                if normalize_text(k) in t_norm:
                    base_key = SYN_BASE[k]; human = base_key.replace('_',' ')
                    if wants_realizadas: candidates.append(base_key + "_realizada")
                    if wants_contratadas: candidates.append(base_key + "_contratadas")
                    break

    final = []; seen = set()
    cols_db = get_table_columns(db_engine)
    for cand in candidates:
        if cand in ('OCI_REAL_ALL', 'OCI_CONTR_ALL'):
            if cand not in seen: seen.add(cand); final.append(cand)
            continue
        real = cand if cand in cols_db else resolve_column(cand, db_engine)
        if not real and "nao" in cand: real = resolve_column(cand.replace("nao","não"), db_engine)
        if not real and "não" in cand: real = resolve_column(cand.replace("não","nao"), db_engine)
        
        key = real or cand
        if key and normalize_text(key) not in _META_COLS_NORMALIZED and key not in seen:
            seen.add(key); final.append(key)

    return final, human

# -------------- safe sum (single column) --------------
def sum_unit_col(db_engine, unit: str, candidate_col: str, year: int=None, month_list: list=None):
    if not candidate_col or normalize_text(candidate_col) in _META_COLS_NORMALIZED:
        return 0

    cols = get_table_columns(db_engine)
    real_col = None
    if candidate_col in cols: real_col = candidate_col
    else: real_col = resolve_column(candidate_col, db_engine)
    
    if not real_col:
        alt = candidate_col.replace("nao","não").replace("não","nao")
        real_col = resolve_column(alt, db_engine)
    if not real_col:
        token = candidate_col.split('_')[0]
        for c in cols:
            if token in normalize_text(c) and normalize_text(c) not in _META_COLS_NORMALIZED:
                real_col = c; break
    if not real_col:
        print(f"[WARN] Coluna não encontrada para candidato '{candidate_col}'")
        return 0

    params = {"unit": unit}
    sql = f'SELECT SUM("{real_col}") AS total FROM {TABLE_NAME} WHERE "{UNIT_COLUMN}" ILIKE :unit'
    if year:
        sql += " AND ano = :year"; params["year"] = int(year)
    if month_list:
        month_clauses = []
        for i,m in enumerate(month_list):
            key = f"m{i}"
            month_clauses.append(f"\"mês\"::text LIKE :{key}")
            params[key] = f"%-{m}-%"
        sql += " AND (" + " OR ".join(month_clauses) + ")"
    try:
        with db_engine.connect() as conn:
            row = conn.execute(text(sql), params).fetchone()
        return int(row[0]) if row and row[0] is not None else 0
    except Exception as e:
        print(f"[ERROR] Query failed for column '{real_col}': {e}")
        return 0

# -------------- period extraction --------------
def extract_years(text):
    ys = re.findall(r'20\d{2}', text)
    return sorted(list(set(int(y) for y in ys)))

def extract_months(text):
    t = text.lower()
    months = []
    for name,num in MESES_EXTENSO.items():
        if re.search(r'\b' + re.escape(name) + r'\b', t):
            if num not in months: months.append(num)
    for i in range(1,5):
        if re.search(rf'\b{i}\s*º?\s*trimestre\b', t) or re.search(rf'\b{["primeiro","segundo","terceiro","quarto"][i-1]}\s*trimestre\b', t):
            for m in TRIMESTRES[str(i)]:
                if m not in months: months.append(m)
    for i in [1,2]:
        if re.search(rf'\b{i}\s*º?\s*semestre\b', t) or re.search(rf'\b{["primeiro","segundo"][i-1]}\s*semestre\b', t):
            for m in SEMESTRES[str(i)]:
                if m not in months: months.append(m)
    return months if months else None

# -------------- unit detection --------------
def detect_units_from_text(text: str, units_list):
    if not units_list: return []
    t = text.lower()
    words = re.findall(r"[a-zA-Zçãõáéíóú0-9]+", t)
    words_norm = [normalize_text(w) for w in words]
    alias_map = {}; unit_aliases = {}
    for u in units_list:
        u_norm = normalize_text(u)
        parts = re.findall(r"[a-zA-Z0-9]+", u_norm)
        aliases = set(parts + [u_norm])
        unit_aliases[u] = aliases
        for a in aliases:
            alias_map.setdefault(a, []).append(u)
    found = []
    for wn in words_norm:
        if wn in alias_map:
            for u in alias_map[wn]:
                if u not in found:
                    found.append(u)
    if not found:
        t_norm = normalize_text(text)
        for u in units_list:
            if normalize_text(u) in t_norm:
                found.append(u)
    return found

# -------------- Get Units List --------------
def get_units_list(db_engine):
    try:
        with db_engine.connect() as conn:
            df = pd.read_sql_query(text(f'SELECT DISTINCT "{UNIT_COLUMN}" FROM {TABLE_NAME}'), conn)
        return sorted([str(x).strip() for x in df[UNIT_COLUMN].dropna().unique()])
    except Exception as e:
        print(f"[WARN] get units failed: {e}")
        return []

# =================================================================
# ================== FUNÇÕES PRINCIPAIS (REATORADAS) =================
# =================================================================

def gerar_resumo_core(db_engine, unit, year=None):
    """
    Função refatorada. Gera o resumo, mas retorna um dict com texto e dataframe.
    """
    resposta_texto = f"📋 Resumo da unidade {unit}{(' ('+str(year)+')') if year else ''}:\n"
    rows = []
    try:
        for logical_base, contr_logical in INDICADORES_RESUMO_LOGICAL:
            cand_real = logical_base + "_realizada"
            cand_contr = contr_logical
            
            real_col = resolve_column(cand_real, db_engine) or resolve_column(logical_base, db_engine) or resolve_column(cand_real.replace("nao","não"), db_engine)
            contr_col = resolve_column(cand_contr, db_engine) if cand_contr else None
            
            val_real = sum_unit_col(db_engine, unit, real_col or cand_real, year)
            val_contr = sum_unit_col(db_engine, unit, contr_col, year) if contr_col else None
            
            pct = (val_real / val_contr * 100.0) if (val_contr and val_contr != 0) else None
            label = (real_col or cand_real).replace("_"," ")
            
            if val_contr is not None and val_contr != 0:
                resposta_texto += f"- {label}: Realizado = {val_real} | Contratado = {val_contr} | Cumprimento = {pct:.1f}%\n"
            else:
                resposta_texto += f"- {label}: Realizado = {val_real}\n"
            rows.append((label, val_real, val_contr or 0))
        
        df = pd.DataFrame({"Realizado":[r[1] for r in rows],"Contratado":[r[2] for r in rows]}, index=[r[0] for r in rows])
        
        return {"texto": resposta_texto, "dataframe": df, "titulo_grafico": f"Resumo - {unit}{(' '+str(year)) if year else ''}"}
    
    except Exception as e:
        return {"texto": f"⚠️ Erro ao gerar resumo: {e}", "dataframe": None, "titulo_grafico": "Erro"}


def processar_pergunta_core(db_engine, text, units_list, override_unit=None):
    """
    Função 'mestra' refatorada. Recebe o texto, processa, e retorna dict com resposta.
    """
    resposta_texto = ""
    dataframe_grafico = None
    titulo_grafico = "Gráfico"

    try:
        units = detect_units_from_text(text, units_list)
        if override_unit:
            units = [override_unit]
        
        years = extract_years(text)
        months = extract_months(text)
        text_low = text.lower()
        year = years[0] if years else None

        # 'resumo' textual trigger
        if re.search(r'\b(resumo|resumir|resuma|relatório|relatorio)\b', text_low):
            if units:
                resultado_resumo = gerar_resumo_core(db_engine, units[0], year)
                return resultado_resumo # Retorna o dict do resumo
            else:
                resposta_texto = "❗ Para resumo, informe a unidade (ex: 'resumo AME CRI 2025')."
                return {"texto": resposta_texto, "dataframe": None, "titulo_grafico": "Erro"}

        candidates, human = detect_indicator_with_status(text, db_engine)
        if not candidates:
            resposta_texto = "❗ Não consegui identificar o indicador. Tente 'consultas', 'exames', 'oci', 'convivencia', etc."
            return {"texto": resposta_texto, "dataframe": None, "titulo_grafico": "Erro"}

        if not units:
            resposta_texto = "❗ Nenhuma unidade detectada — por favor informe as unidades (ex: 'AME CRI, Andradina')."
            return {"texto": resposta_texto, "dataframe": None, "titulo_grafico": "Erro"}

        # compute results:
        results = {}
        for u in units:
            results[u] = {}
            for cand in candidates:
                if cand == 'OCI_REAL_ALL' or cand == 'OCI_CONTR_ALL':
                    real_cols, contr_cols = find_all_oci_grouped(db_engine, wants_realizadas=(cand=='OCI_REAL_ALL'), wants_contratadas=(cand=='OCI_CONTR_ALL'))
                    cols_to_sum = real_cols if cand == 'OCI_REAL_ALL' else contr_cols
                    tot = 0
                    for oc in cols_to_sum:
                        tot += sum_unit_col(db_engine, u, oc, year, months)
                    results[u][cand] = tot
                else:
                    tot = sum_unit_col(db_engine, u, cand, year, months)
                    results[u][cand] = tot

        # present results
        if len(candidates) == 1:
            cand = candidates[0]
            label = cand.replace("_"," ")
            resposta_texto += f"📊 Totais para {label}{(' em '+str(year)) if year else ''}:\n"
            plot_rows = []
            for u in units:
                v = results[u].get(cand, 0)
                resposta_texto += f"- {u}: {v}\n"
                plot_rows.append((u, v))
            dataframe_grafico = pd.DataFrame(plot_rows, columns=["Unidade", "Total"]).set_index("Unidade")
            titulo_grafico = label

        else:
            cand_labels = [c.replace("_"," ") for c in candidates]
            titulo_grafico = " / ".join(cand_labels)
            resposta_texto += f"📊 Totais para {', '.join(cand_labels)}{(' em '+str(year)) if year else ''}:\n"
            plot_dict = {}
            for u in units:
                row = {}
                for cand in candidates:
                    row[cand.replace("_"," ")] = results[u].get(cand, 0)
                plot_dict[u] = row
                parts = [f"{k.replace('_',' ')} = {v}" for k,v in results[u].items()]
                resposta_texto += f"- {u}: " + "; ".join(parts) + "\n"
                
                contr_val = None; real_val = None
                for cand in candidates:
                    k = cand.lower()
                    if "contrat" in k or cand == 'OCI_CONTR_ALL': contr_val = results[u].get(cand, 0)
                    if "real" in k or cand == 'OCI_REAL_ALL':
                        real_val = results[u].get(cand, 0) if real_val is None else real_val + results[u].get(cand,0)
                
                if contr_val and contr_val != 0:
                    pct = (real_val / contr_val * 100.0) if real_val is not None else None
                    if pct is not None:
                        resposta_texto += f"  → Cumprimento {pct:.1f}%\n"
            
            dataframe_grafico = pd.DataFrame.from_dict({u: plot_dict[u] for u in plot_dict}, orient='index')

        return {"texto": resposta_texto, "dataframe": dataframe_grafico, "titulo_grafico": titulo_grafico}

    except Exception as e:
        print(f"[ERROR] Core process error: {e}")
        return {"texto": f"⚠️ Erro inesperado: {e}", "dataframe": None, "titulo_grafico": "Erro"}