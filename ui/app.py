"""
Clearance chat UI with a user switcher.

Run (API must be running first):
  streamlit run ui/app.py
  
"""
import os

import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()
API_URL = os.getenv("API_URL", "http://localhost:8000")

st.set_page_config(page_title="Clearance", page_icon="🔐")


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------
@st.cache_data(ttl=300)
def list_users() -> list[dict]:
    r = requests.get(f"{API_URL}/auth/users", timeout=10)
    r.raise_for_status()
    return r.json()


def fetch_token(username: str) -> str:
    r = requests.post(f"{API_URL}/auth/token", json={"username": username}, timeout=10)
    r.raise_for_status()
    return r.json()["access_token"]


def call_ask(question: str, history: list[dict]) -> dict:
    def _post():
        return requests.post(
            f"{API_URL}/ask",
            json={"question": question, "history": history},   # no role here, ever
            headers={"Authorization": f"Bearer {st.session_state.token}"},
            timeout=120,
        )
    r = _post()
    if r.status_code == 401:                        # token expired -> refresh once
        st.session_state.token = fetch_token(st.session_state.username)
        r = _post()
    r.raise_for_status()
    return r.json()


def md_safe(text: str) -> str:
    return text.replace("$", r"\$")                 # "$130k" would otherwise render as LaTeX


def render(msg: dict) -> None:
    with st.chat_message(msg["role"]):
        st.markdown(md_safe(msg["content"]))
        cites = msg.get("citations") or []
        if cites:
            with st.expander(f"Sources ({len(cites)})"):
                for c in cites:
                    link = f"[{c['title']}]({c['url']})" if c["url"].startswith("http") \
                        else f"{c['title']} `{c['url']}`"
                    st.markdown(f"**[{c['n']}]** {link}  \n{c['heading']}")
        if msg.get("meta"):
            st.caption(msg["meta"])


# ---------------------------------------------------------------------------
# Sidebar: user switcher
# ---------------------------------------------------------------------------
try:
    users = list_users()
except requests.RequestException:
    st.error(f"Can't reach the API at {API_URL}. Start it with: uvicorn api.main:app --port 8000")
    st.stop()

labels = {u["username"]: f"{u['name']} ({', '.join(u['roles'])})" for u in users}

with st.sidebar:
    st.header("🔐 Clearance")
    username = st.selectbox("Signed in as", list(labels), format_func=labels.get)
    st.caption("Switching user fetches a **new token**. The UI never sends a role: "
               "the API reads roles from the signed token.")
    if st.button("Clear chat"):
        st.session_state.messages = []

# New user -> new token + fresh chat (one user's answers never show for another)
if st.session_state.get("username") != username:
    st.session_state.username = username
    st.session_state.token = fetch_token(username)
    st.session_state.messages = []

st.title("Company knowledge assistant")
st.caption(f"Answers come only from documents **{labels[username]}** is allowed to see.")

# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------
for m in st.session_state.messages:
    render(m)

if question := st.chat_input("Ask about policies, benefits, incidents..."):
    user_msg = {"role": "user", "content": question}
    st.session_state.messages.append(user_msg)
    render(user_msg)

    history = [{"role": m["role"], "content": m["content"]}
               for m in st.session_state.messages[:-1]][-6:]
    try:
        with st.spinner("Searching documents you can access..."):
            res = call_ask(question, history)
        bot_msg = {
            "role": "assistant",
            "content": res["answer"],
            "citations": res.get("citations", []),
            "meta": f"{res['status']} · {res['latency_s']}s · "
                    f"{res['usage'].get('llm_calls', 0)} LLM calls",
        }
    except requests.RequestException as e:
        bot_msg = {"role": "assistant", "content": f"⚠️ Request failed: {e}"}

    st.session_state.messages.append(bot_msg)
    render(bot_msg)