
import os
import sqlite3
import uuid
from datetime import datetime

import streamlit as st
from dotenv import load_dotenv
from openai import OpenAI

# --------------------------------------------------
# CONFIGURAÇÕES
# --------------------------------------------------

load_dotenv()

DB = "jarbas_memoria.db"
MODEL = "openai/gpt-oss-20b"

st.set_page_config(
    page_title="JARBAS O INTELI-JEGUE",
    page_icon="🤖",
    layout="wide"
)

# --------------------------------------------------
# BANCO DE DADOS
# --------------------------------------------------

def conectar():
    conn = sqlite3.connect(DB)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def inicializar_banco():
    with conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS conversas (
                id TEXT PRIMARY KEY,
                titulo TEXT NOT NULL,
                criada_em TEXT NOT NULL,
                atualizada_em TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS mensagens_chat (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversa_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                criada_em TEXT NOT NULL,
                FOREIGN KEY (conversa_id)
                    REFERENCES conversas(id)
                    ON DELETE CASCADE
            )
        """)

        # Migra as mensagens do sistema antigo
        tabelas = conn.execute("""
            SELECT name FROM sqlite_master
            WHERE type='table'
        """).fetchall()

        nomes = [t[0] for t in tabelas]

        if "mensagens" in nomes:
            quantidade = conn.execute(
                "SELECT COUNT(*) FROM conversas"
            ).fetchone()[0]

            if quantidade == 0:
                antigas = conn.execute("""
                    SELECT role, content
                    FROM mensagens
                    ORDER BY id
                """).fetchall()

                if antigas:
                    agora = datetime.now().isoformat()
                    conversa_id = str(uuid.uuid4())

                    conn.execute("""
                        INSERT INTO conversas
                        (id, titulo, criada_em, atualizada_em)
                        VALUES (?, ?, ?, ?)
                    """, (
                        conversa_id,
                        "Conversa anterior",
                        agora,
                        agora
                    ))

                    conn.executemany("""
                        INSERT INTO mensagens_chat
                        (conversa_id, role, content, criada_em)
                        VALUES (?, ?, ?, ?)
                    """, [
                        (conversa_id, role, content, agora)
                        for role, content in antigas
                    ])

            if "mensagens_antigas_backup" not in nomes:
                conn.execute("""
                    ALTER TABLE mensagens
                    RENAME TO mensagens_antigas_backup
                """)


def criar_conversa():
    conversa_id = str(uuid.uuid4())
    agora = datetime.now().isoformat()

    with conectar() as conn:
        conn.execute("""
            INSERT INTO conversas
            (id, titulo, criada_em, atualizada_em)
            VALUES (?, ?, ?, ?)
        """, (
            conversa_id,
            "Nova conversa",
            agora,
            agora
        ))

    return conversa_id


def listar_conversas():
    with conectar() as conn:
        return conn.execute("""
            SELECT id, titulo
            FROM conversas
            ORDER BY atualizada_em DESC
        """).fetchall()


def carregar_mensagens(conversa_id):
    with conectar() as conn:
        return conn.execute("""
            SELECT role, content
            FROM mensagens_chat
            WHERE conversa_id = ?
            ORDER BY id
        """, (conversa_id,)).fetchall()


def salvar_mensagem(conversa_id, role, content):
    agora = datetime.now().isoformat()

    with conectar() as conn:
        conn.execute("""
            INSERT INTO mensagens_chat
            (conversa_id, role, content, criada_em)
            VALUES (?, ?, ?, ?)
        """, (conversa_id, role, content, agora))

        conn.execute("""
            UPDATE conversas
            SET atualizada_em = ?
            WHERE id = ?
        """, (agora, conversa_id))


def atualizar_titulo(conversa_id, titulo):
    titulo = titulo.strip().replace("\n", " ")[:45]

    with conectar() as conn:
        conn.execute("""
            UPDATE conversas
            SET titulo = ?
            WHERE id = ? AND titulo = 'Nova conversa'
        """, (titulo or "Nova conversa", conversa_id))


def excluir_conversa(conversa_id):
    with conectar() as conn:
        conn.execute(
            "DELETE FROM conversas WHERE id = ?",
            (conversa_id,)
        )


# --------------------------------------------------
# INICIALIZAÇÃO
# --------------------------------------------------

inicializar_banco()

if "active_chat_id" not in st.session_state:
    conversas = listar_conversas()

    if conversas:
        st.session_state.active_chat_id = conversas[0][0]
    else:
        st.session_state.active_chat_id = criar_conversa()

if "chat_picker" not in st.session_state:
    st.session_state.chat_picker = st.session_state.active_chat_id

# --------------------------------------------------
# CONEXÃO COM A INTELIGÊNCIA ARTIFICIAL
# --------------------------------------------------

api_key = os.getenv("GROQ_API_KEY")

if not api_key:
    st.error(
        "Não encontrei sua chave GROQ_API_KEY. "
        "Confira o arquivo .env dentro da pasta Jarbas."
    )
    st.stop()

client = OpenAI(
    api_key=api_key,
    base_url="https://api.groq.com/openai/v1"
)

# --------------------------------------------------
# BARRA LATERAL
# --------------------------------------------------

with st.sidebar:
    st.title("🤖 JARBAS")
    st.caption("O Inteli-Jegue")

    st.divider()

    if st.button("➕ Nova conversa", use_container_width=True):
        novo_id = criar_conversa()
        st.session_state.active_chat_id = novo_id
        st.session_state.chat_picker = novo_id
        st.rerun()

    st.subheader("📚 Histórico")

    conversas = listar_conversas()
    titulos = {c[0]: c[1] for c in conversas}
    ids = list(titulos.keys())

    if ids:
        if st.session_state.active_chat_id not in ids:
            st.session_state.active_chat_id = ids[0]

        if st.session_state.chat_picker not in ids:
            st.session_state.chat_picker = st.session_state.active_chat_id

        selecionada = st.selectbox(
            "Suas conversas",
            options=ids,
            format_func=lambda x: titulos.get(x, "Conversa"),
            key="chat_picker"
        )

        st.session_state.active_chat_id = selecionada

        st.divider()

        if st.button(
            "🗑️ Excluir conversa aberta",
            use_container_width=True
        ):
            excluir_conversa(selecionada)

            restantes = listar_conversas()

            if restantes:
                novo_id = restantes[0][0]
            else:
                novo_id = criar_conversa()

            st.session_state.active_chat_id = novo_id
            st.session_state.chat_picker = novo_id
            st.rerun()

    st.caption("Suas conversas ficam salvas neste computador.")

# --------------------------------------------------
# TELA PRINCIPAL
# --------------------------------------------------

conversa_id = st.session_state.active_chat_id
mensagens = carregar_mensagens(conversa_id)

st.title("🤖 JARBAS O INTELI-JEGUE")
st.caption("Seu parceiro de inteligência artificial.")

if not mensagens:
    st.info(
        "E aí, meu parceiro! Pode começar a conversar comigo. 😁"
    )

# Mostra somente a conversa selecionada
for role, content in mensagens:
    with st.chat_message(role):
        st.markdown(content)

# --------------------------------------------------
# ENVIO DE MENSAGEM
# --------------------------------------------------

pergunta = st.chat_input("Fala comigo, meu parceiro...")

if pergunta:
    salvar_mensagem(conversa_id, "user", pergunta)

    if not mensagens:
        atualizar_titulo(conversa_id, pergunta)

    historico = carregar_mensagens(conversa_id)

    # Envia somente as últimas 20 mensagens desta conversa
    contexto = [
        {"role": role, "content": content}
        for role, content in historico[-20:]
    ]

    instrucoes = {
        "role": "system",
        "content": (
                    "Você é JARBAS O INTELI-JEGUE, uma inteligência artificial "
        "criada por Wesley Luiz Costa. Você foi desenvolvido em "
        "Python, usando Streamlit na interface e a API da Groq "
        "para acessar o modelo de inteligência artificial. "
        "Você NÃO é o ChatGPT, NÃO foi criado pela OpenAI e NÃO "
        "é o GPT-4. Nunca diga que é o ChatGPT ou GPT-4. "
        "Quando perguntarem quem criou você, responda que foi "
        "Wesley Luiz Costa. Quando perguntarem como foi criado, "
        "explique sua tecnologia de forma verdadeira, sem inventar. "
        "Sua personalidade é inteligente, bem-humorada e adaptável. "
        "Fale português brasileiro, seja natural e direto. "
        "Considere o histórico da conversa."
      )
    }

    with st.chat_message("user"):
        st.markdown(pergunta)

    with st.chat_message("assistant"):
        try:
            with st.spinner("Jarbas está pensando..."):
                resposta = client.chat.completions.create(
                    model=MODEL,
                    messages=[instrucoes] + contexto
                )

                texto = resposta.choices[0].message.content

                if not texto:
                    texto = "Não consegui formular uma resposta."

                st.markdown(texto)

                salvar_mensagem(
                    conversa_id,
                    "assistant",
                    texto
                )

        except Exception as erro:
            st.error("Não consegui responder desta vez.")
            st.caption(str(erro))

    st.rerun()
