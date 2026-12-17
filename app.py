import os
import uuid
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import streamlit as st
from openai import OpenAI
from supabase import create_client, Client

# ==========================================================
# JARBAS O INTELI-JEGUE — autenticação, convites e histórico
# ==========================================================

MODEL = "openai/gpt-oss-20b"
APP_TITLE = "JARBAS O INTELI-JEGUE"

st.set_page_config(page_title=APP_TITLE, page_icon="🤖", layout="wide")


def get_secret(name: str, default=None):
    """Lê primeiro os Secrets do Streamlit Cloud; depois variáveis locais."""
    try:
        value = st.secrets.get(name, None)
        if value not in (None, ""):
            return value
    except Exception:
        pass
    return os.getenv(name, default)


SUPABASE_URL = get_secret("SUPABASE_URL")
SUPABASE_KEY = get_secret("SUPABASE_KEY")
SUPABASE_SERVICE_ROLE_KEY = get_secret("SUPABASE_SERVICE_ROLE_KEY")
GROQ_API_KEY = get_secret("GROQ_API_KEY")

missing = [
    name for name, value in {
        "SUPABASE_URL": SUPABASE_URL,
        "SUPABASE_KEY": SUPABASE_KEY,
        "SUPABASE_SERVICE_ROLE_KEY": SUPABASE_SERVICE_ROLE_KEY,
        "GROQ_API_KEY": GROQ_API_KEY,
    }.items() if not value
]

if missing:
    st.error("Faltam estas configurações nos Secrets do Streamlit: " + ", ".join(missing))
    st.info("Não cole suas chaves aqui no chat. Adicione-as em Settings → Secrets no Streamlit Cloud.")
    st.stop()

try:
    auth_client: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
    admin_client: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
    ai_client = OpenAI(api_key=GROQ_API_KEY, base_url="https://api.groq.com/openai/v1")
except Exception as e:
    st.error("Não foi possível iniciar as conexões. Confira os Secrets do Streamlit.")
    st.caption(str(e))
    st.stop()


def now_utc():
    return datetime.now(timezone.utc)


def hash_invite(code: str) -> str:
    return hashlib.sha256(code.strip().encode("utf-8")).hexdigest()


def clear_login():
    for key in ("access_token", "refresh_token", "user", "active_chat_id", "chat_picker"):
        st.session_state.pop(key, None)


def current_user():
    token = st.session_state.get("access_token")
    if not token:
        return None
    try:
        result = auth_client.auth.get_user(token)
        return result.user
    except Exception:
        clear_login()
        return None


def sign_in(email: str, password: str):
    result = auth_client.auth.sign_in_with_password({"email": email.strip(), "password": password})
    st.session_state.access_token = result.session.access_token
    st.session_state.refresh_token = result.session.refresh_token
    st.session_state.user = {
        "id": result.user.id,
        "email": result.user.email,
    }
    return result.user


def register_with_invite(name: str, email: str, password: str, code: str):
    email = email.strip().lower()
    invite = (
        admin_client.table("convites")
        .select("id,email,token_hash,usado,expira_em")
        .eq("email", email)
        .eq("token_hash", hash_invite(code))
        .eq("usado", False)
        .limit(1)
        .execute()
    )
    if not invite.data:
        raise ValueError("Convite inválido, já utilizado ou destinado a outro e-mail.")

    row = invite.data[0]
    expires = datetime.fromisoformat(row["expira_em"].replace("Z", "+00:00"))
    if expires <= now_utc():
        raise ValueError("Este convite expirou. Peça ao administrador um novo convite.")

    created = admin_client.auth.admin.create_user({
        "email": email,
        "password": password,
        "email_confirm": True,
        "user_metadata": {"nome": name.strip()},
    })
    user = created.user

    # O trigger do banco cria o perfil. Atualizamos o nome sem alterar a função.
    admin_client.table("perfis").update({"nome": name.strip()}).eq("id", user.id).execute()
    admin_client.table("convites").update({"usado": True}).eq("id", row["id"]).execute()
    return user


def get_profile(user_id: str):
    result = admin_client.table("perfis").select(
        "id,email,nome,funcao,ativo,criado_em"
    ).eq("id", user_id).limit(1).execute()
    return result.data[0] if result.data else None


def require_active_profile(user):
    profile = get_profile(user.id)
    if not profile or not profile.get("ativo", True):
        clear_login()
        st.error("Sua conta está desativada ou seu perfil não foi criado. Fale com o administrador.")
        st.stop()
    return profile


def list_chats(user_id: str):
    result = (
        admin_client.table("conversas")
        .select("id,titulo,criada_em,atualizada_em")
        .eq("usuario_id", user_id)
        .order("atualizada_em", desc=True)
        .execute()
    )
    return result.data or []


def create_chat(user_id: str):
    chat_id = str(uuid.uuid4())
    stamp = now_utc().isoformat()
    admin_client.table("conversas").insert({
        "id": chat_id,
        "usuario_id": user_id,
        "titulo": "Nova conversa",
        "criada_em": stamp,
        "atualizada_em": stamp,
    }).execute()
    return chat_id


def get_messages(chat_id: str, user_id: str):
    result = (
        admin_client.table("mensagens")
        .select("papel,conteudo")
        .eq("conversa_id", chat_id)
        .eq("usuario_id", user_id)
        .order("criado_em")
        .execute()
    )
    return [(m["papel"], m["conteudo"]) for m in (result.data or [])]


def save_message(chat_id: str, user_id: str, role: str, content: str):
    stamp = now_utc().isoformat()
    admin_client.table("mensagens").insert({
        "conversa_id": chat_id,
        "usuario_id": user_id,
        "papel": role,
        "conteudo": content,
        "criado_em": stamp,
    }).execute()
    admin_client.table("conversas").update({
        "atualizada_em": stamp
    }).eq("id", chat_id).eq("usuario_id", user_id).execute()


def update_chat_title(chat_id: str, user_id: str, title: str):
    title = title.strip().replace("\n", " ")[:45] or "Nova conversa"
    admin_client.table("conversas").update({"titulo": title}).eq(
        "id", chat_id
    ).eq("usuario_id", user_id).eq("titulo", "Nova conversa").execute()


def delete_chat(chat_id: str, user_id: str):
    # As mensagens são removidas pela regra ON DELETE CASCADE do banco.
    admin_client.table("conversas").delete().eq("id", chat_id).eq("usuario_id", user_id).execute()


def create_invite(email: str, admin_id: str):
    email = email.strip().lower()
    if not email or "@" not in email:
        raise ValueError("Informe um e-mail válido.")
    code = secrets.token_urlsafe(24)
    stamp = now_utc()
    admin_client.table("convites").insert({
        "email": email,
        "token_hash": hash_invite(code),
        "criado_por": admin_id,
        "usado": False,
        "expira_em": (stamp + timedelta(days=7)).isoformat(),
        "criado_em": stamp.isoformat(),
    }).execute()
    return code


def list_users():
    result = admin_client.table("perfis").select(
        "id,email,nome,funcao,ativo,criado_em"
    ).order("criado_em", desc=True).execute()
    return result.data or []


def system_prompt():
    return {
        "role": "system",
        "content": (
            "Você é JARBAS O INTELI-JEGUE, uma inteligência artificial criada por "
            "Wesley Luiz Costa. Você foi desenvolvido em Python, usando Streamlit "
            "na interface e a API da Groq para acessar o modelo de inteligência artificial. "
            "Você NÃO é o ChatGPT, NÃO foi criado pela OpenAI e NÃO é o GPT-4. "
            "Nunca diga que é o ChatGPT ou GPT-4. Quando perguntarem quem criou você, "
            "responda que foi Wesley Luiz Costa. Quando perguntarem como foi criado, "
            "explique sua tecnologia de forma verdadeira, sem inventar. "
            "Sua personalidade é inteligente, bem-humorada e adaptável. "
            "Fale português brasileiro, seja natural e direto. Considere o histórico da conversa."
        ),
    }


# ----------------------- AUTENTICAÇÃO -----------------------

user = current_user()

if user is None:
    st.title("🤖 JARBAS O INTELI-JEGUE")
    st.caption("Acesso privado — entre com sua conta ou use um convite.")

    tab_login, tab_register = st.tabs(["Entrar", "Criar conta com convite"])

    with tab_login:
        with st.form("login_form"):
            login_email = st.text_input("E-mail", key="login_email")
            login_password = st.text_input("Senha", type="password", key="login_password")
            login_submit = st.form_submit_button("Entrar", use_container_width=True)
        if login_submit:
            try:
                sign_in(login_email, login_password)
                st.rerun()
            except Exception:
                st.error("Não foi possível entrar. Confira o e-mail e a senha.")

    with tab_register:
        with st.form("register_form"):
            reg_name = st.text_input("Seu nome")
            reg_email = st.text_input("E-mail do convite")
            reg_code = st.text_input("Código do convite")
            reg_password = st.text_input("Crie uma senha", type="password")
            reg_password2 = st.text_input("Repita a senha", type="password")
            register_submit = st.form_submit_button("Criar minha conta", use_container_width=True)
        if register_submit:
            if len(reg_password) < 8:
                st.error("A senha precisa ter pelo menos 8 caracteres.")
            elif reg_password != reg_password2:
                st.error("As senhas não são iguais.")
            elif not reg_name.strip():
                st.error("Informe seu nome.")
            else:
                try:
                    register_with_invite(reg_name, reg_email, reg_password, reg_code)
                    sign_in(reg_email, reg_password)
                    st.success("Conta criada! Bem-vindo ao JARBAS.")
                    st.rerun()
                except Exception as e:
                    st.error(str(e))
    st.stop()


profile = require_active_profile(user)
user_id = user.id
is_admin = profile.get("funcao") == "admin"

# ----------------------- BARRA LATERAL -----------------------

with st.sidebar:
    st.title("🤖 JARBAS")
    st.caption("O Inteli-Jegue")
    st.write(f"Olá, **{profile.get('nome') or user.email}**")
    if st.button("Sair da conta", use_container_width=True):
        clear_login()
        st.rerun()

    st.divider()
    if st.button("➕ Nova conversa", use_container_width=True):
        st.session_state.active_chat_id = create_chat(user_id)
        st.rerun()

    st.subheader("📚 Seu histórico")
    chats = list_chats(user_id)
    chat_map = {c["id"]: c["titulo"] for c in chats}
    chat_ids = list(chat_map.keys())

    if not chat_ids:
        st.session_state.active_chat_id = create_chat(user_id)
        st.rerun()

    if st.session_state.get("active_chat_id") not in chat_ids:
        st.session_state.active_chat_id = chat_ids[0]

    selected_chat = st.selectbox(
        "Suas conversas",
        options=chat_ids,
        format_func=lambda chat_id: chat_map.get(chat_id, "Conversa"),
        key="chat_picker",
    )
    st.session_state.active_chat_id = selected_chat

    if st.button("🗑️ Excluir conversa aberta", use_container_width=True):
        delete_chat(selected_chat, user_id)
        st.session_state.pop("chat_picker", None)
        st.session_state.active_chat_id = None
        st.rerun()

    if is_admin:
        st.divider()
        st.subheader("🛠️ Administração")
        admin_page = st.radio("Painel", ["Chat", "Convites e usuários"], label_visibility="collapsed")
    else:
        admin_page = "Chat"


# ----------------------- PAINEL ADMINISTRATIVO -----------------------

if is_admin and admin_page == "Convites e usuários":
    st.title("🛠️ Painel administrativo")
    st.subheader("Gerar convite")
    with st.form("invite_form"):
        invite_email = st.text_input("E-mail da pessoa que você quer convidar")
        invite_submit = st.form_submit_button("Gerar convite")
    if invite_submit:
        try:
            invite_code = create_invite(invite_email, user_id)
            st.success("Convite criado. Ele vale por 7 dias e só funciona para o e-mail informado.")
            st.code(invite_code)
            st.warning("Copie e envie esse código diretamente à pessoa convidada. Ele não será mostrado novamente.")
        except Exception as e:
            st.error("Não foi possível criar o convite.")
            st.caption(str(e))

    st.divider()
    st.subheader("Usuários cadastrados")
    try:
        users = list_users()
        if users:
            st.dataframe(
                [{
                    "Nome": u.get("nome"),
                    "E-mail": u.get("email"),
                    "Função": u.get("funcao"),
                    "Ativo": u.get("ativo"),
                    "Criado em": u.get("criado_em"),
                } for u in users],
                use_container_width=True,
                hide_index=True,
            )
            st.caption("A alteração de permissões e a desativação de contas serão adicionadas em uma etapa protegida.")
        else:
            st.info("Ainda não há usuários cadastrados.")
    except Exception as e:
        st.error("Não foi possível carregar a lista de usuários.")
        st.caption(str(e))

    st.stop()


# ----------------------- CHAT -----------------------

chat_id = st.session_state.active_chat_id
messages = get_messages(chat_id, user_id)

st.title("🤖 JARBAS O INTELI-JEGUE")
st.caption("Seu parceiro de inteligência artificial.")

if not messages:
    st.info("E aí, meu parceiro! Pode começar a conversar comigo. 😁")

for role, content in messages:
    display_role = "assistant" if role == "assistant" else "user"
    with st.chat_message(display_role):
        st.markdown(content)

question = st.chat_input("Fala comigo, meu parceiro...")

if question:
    save_message(chat_id, user_id, "user", question)
    if not messages:
        update_chat_title(chat_id, user_id, question)

    history = get_messages(chat_id, user_id)
    context = [{"role": role, "content": content} for role, content in history[-20:]]

    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        try:
            with st.spinner("Jarbas está pensando..."):
                response = ai_client.chat.completions.create(
                    model=MODEL,
                    messages=[system_prompt()] + context,
                )
                answer = response.choices[0].message.content or "Não consegui formular uma resposta."
                st.markdown(answer)
                save_message(chat_id, user_id, "assistant", answer)
        except Exception as error:
            st.error("Não consegui responder desta vez.")
            st.caption(str(error))
    st.rerun()
