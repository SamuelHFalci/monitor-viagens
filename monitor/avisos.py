"""Envio de avisos: push no celular (ntfy) e/ou Telegram.

ntfy (recomendado, gratuito, sem conta):
  1. Instale o app "ntfy" (iPhone ou Android).
  2. No app, toque em + e assine o tópico definido em NTFY_TOPIC.
  O nome do tópico funciona como senha: quem souber o nome recebe os avisos.
  Use um nome difícil de adivinhar.

Variáveis de ambiente:
  NTFY_TOPIC       tópico do ntfy (ativa o push)
  NTFY_SERVER      opcional, padrão https://ntfy.sh
  DASHBOARD_URL    opcional, link aberto ao tocar na notificação
  TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID   opcionais
"""
from __future__ import annotations

import os
import sys

import requests


def configurado() -> bool:
    return bool(os.environ.get("NTFY_TOPIC") or
                (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")))


def enviar(titulo: str, texto: str, prioridade: int = 3, tags: list[str] | None = None) -> bool:
    """prioridade: 1 (mínima) a 5 (urgente). Retorna True se algum canal enviou."""
    ok = False
    topico = os.environ.get("NTFY_TOPIC")
    if topico:
        corpo = {"topic": topico, "title": titulo, "message": texto,
                 "priority": prioridade, "tags": tags or []}
        url = os.environ.get("DASHBOARD_URL")
        if url:
            corpo["click"] = url
            corpo["actions"] = [{"action": "view", "label": "Abrir dashboard", "url": url}]
        try:
            r = requests.post(os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/"),
                              json=corpo, timeout=30)
            r.raise_for_status()
            ok = True
        except Exception as e:
            print(f"  ! ntfy: {e}", file=sys.stderr)

    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if token and chat:
        try:
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": f"{titulo}\n{texto}"}, timeout=30).raise_for_status()
            ok = True
        except Exception as e:
            print(f"  ! telegram: {e}", file=sys.stderr)
    return ok
