"""The transactional messages, in English and European Portuguese.

Table layout with inline styles, because mail clients ignore most of what a
browser honours. No images, no web fonts, no tracking: nothing is fetched when
the message is opened. The colours are the light theme of the site.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from typing import Literal

Locale = Literal["en", "pt"]
Kind = Literal[
    "register", "already_registered", "verify_email", "password_reset", "password_changed"
]


@dataclass(frozen=True)
class Copy:
    subject: str
    heading: str
    body: str
    action: str
    ignore: str
    #: Carries `{expiry}` when the link expires; empty when it does not.
    expiry: str = ""


_COPY: dict[Locale, dict[Kind, Copy]] = {
    "en": {
        "register": Copy(
            subject="Confirm your email to create your account",
            heading="Confirm your email",
            body="Someone asked to create an account for this address. Confirm it is yours and choose your password.",
            action="Create my account",
            expiry="This link works once and expires in {expiry}.",
            ignore="If this was not you, ignore this email. No account has been created.",
        ),
        "already_registered": Copy(
            subject="You already have an account",
            heading="You already have an account",
            body="Someone asked to create an account for this address, and there already is one. Sign in, or use “Forgot your password?” on the sign-in page.",
            action="Sign in",
            ignore="If this was not you, ignore this email. Nothing has changed.",
        ),
        "verify_email": Copy(
            subject="Confirm your email address",
            heading="Confirm your email address",
            body="Confirm that this address belongs to your account. You will be asked to sign in first if you are not already.",
            action="Confirm email",
            expiry="This link works once and expires in {expiry}.",
            ignore="If you did not ask for this, ignore this email. Nothing has changed.",
        ),
        "password_reset": Copy(
            subject="Reset your password",
            heading="Reset your password",
            body="A password reset was requested for the account with this address.",
            action="Choose a new password",
            expiry="This link works once and expires in {expiry}.",
            ignore="If you did not ask for this, ignore this email. Your password stays the same.",
        ),
        "password_changed": Copy(
            subject="Your password was changed",
            heading="Your password was changed",
            body="The password for your account was just changed and every session was signed out.",
            action="This was not me",
            ignore="If you made this change, there is nothing to do.",
        ),
    },
    "pt": {
        "register": Copy(
            subject="Confirme o email para criar a sua conta",
            heading="Confirme o seu email",
            body="Foi pedida a criação de uma conta para este endereço. Confirme que é seu e escolha a palavra-passe.",
            action="Criar a minha conta",
            expiry="Esta ligação funciona uma única vez e expira dentro de {expiry}.",
            ignore="Se não fez este pedido, ignore este email. Nenhuma conta foi criada.",
        ),
        "already_registered": Copy(
            subject="Já tem uma conta",
            heading="Já tem uma conta",
            body="Foi pedida a criação de uma conta para este endereço, e já existe uma. Inicie sessão ou use “Esqueceu-se da palavra-passe?” na página de entrada.",
            action="Iniciar sessão",
            ignore="Se não fez este pedido, ignore este email. Nada foi alterado.",
        ),
        "verify_email": Copy(
            subject="Confirme o seu endereço de email",
            heading="Confirme o seu endereço de email",
            body="Confirme que este endereço pertence à sua conta. Se não tiver sessão iniciada, ser-lhe-á pedido que a inicie primeiro.",
            action="Confirmar email",
            expiry="Esta ligação funciona uma única vez e expira dentro de {expiry}.",
            ignore="Se não fez este pedido, ignore este email. Nada foi alterado.",
        ),
        "password_reset": Copy(
            subject="Redefinir a palavra-passe",
            heading="Redefinir a palavra-passe",
            body="Foi pedida a redefinição da palavra-passe da conta com este endereço.",
            action="Escolher nova palavra-passe",
            expiry="Esta ligação funciona uma única vez e expira dentro de {expiry}.",
            ignore="Se não fez este pedido, ignore este email. A palavra-passe mantém-se.",
        ),
        "password_changed": Copy(
            subject="A sua palavra-passe foi alterada",
            heading="A sua palavra-passe foi alterada",
            body="A palavra-passe da sua conta acabou de ser alterada e todas as sessões foram terminadas.",
            action="Não fui eu",
            ignore="Se fez esta alteração, não precisa de fazer nada.",
        ),
    },
}

_FOOTER: dict[Locale, tuple[str, str]] = {
    "en": (
        "If the button does not work, copy this address into your browser:",
        "You are receiving this because of an account request on {product}.",
    ),
    "pt": (
        "Se o botão não funcionar, copie este endereço para o navegador:",
        "Recebeu este email por causa de um pedido relativo a uma conta no {product}.",
    ),
}


def format_expiry(seconds: int, locale: Locale) -> str:
    if seconds >= 7_200 and seconds % 3_600 == 0:
        count, unit = seconds // 3_600, {"en": "hours", "pt": "horas"}[locale]
    else:
        count, unit = seconds // 60, {"en": "minutes", "pt": "minutos"}[locale]
    return f"{count} {unit}"


@dataclass(frozen=True)
class Rendered:
    subject: str
    html: str
    text: str


def render(
    kind: Kind, locale: Locale, *, link: str, product: str, ttl_seconds: int | None = None
) -> Rendered:
    copy = _COPY[locale][kind]
    fallback, reason = _FOOTER[locale]
    reason = reason.format(product=product)
    expiry = (
        copy.expiry.format(expiry=format_expiry(ttl_seconds, locale))
        if copy.expiry and ttl_seconds
        else ""
    )

    text = "\n\n".join(
        part
        for part in (
            product,
            copy.heading,
            copy.body,
            f"{copy.action}: {link}",
            expiry,
            copy.ignore,
            reason,
        )
        if part
    )

    href = escape(link, quote=True)
    font = "font-family:Arial,Helvetica,sans-serif"
    note = f"margin:0 0 12px;{font};font-size:13px;line-height:20px;color:#5b6673"
    expiry_html = f'<p style="{note}">{escape(expiry)}</p>' if expiry else ""
    html = f"""<!doctype html>
<html lang="{"pt-PT" if locale == "pt" else "en"}">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>{escape(copy.subject)}</title></head>
<body style="margin:0;padding:0;background:#f4f6f8">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f6f8">
<tr><td align="center" style="padding:32px 16px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border:1px solid #e2e6ec;border-radius:10px">
<tr><td style="padding:20px 28px;border-bottom:1px solid #e2e6ec;{font};font-size:14px;font-weight:bold;color:#0c1116">
<span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:#0b7a5c;margin-right:8px"></span>{escape(product)}</td></tr>
<tr><td style="padding:28px">
<h1 style="margin:0 0 12px;{font};font-size:22px;line-height:28px;color:#0c1116">{escape(copy.heading)}</h1>
<p style="margin:0 0 24px;{font};font-size:15px;line-height:23px;color:#0c1116">{escape(copy.body)}</p>
<table role="presentation" cellpadding="0" cellspacing="0" style="margin:0 0 24px"><tr>
<td style="border-radius:6px;background:#0b7a5c">
<a href="{href}" style="display:inline-block;padding:12px 22px;{font};font-size:15px;font-weight:bold;color:#ffffff;text-decoration:none">{escape(copy.action)}</a>
</td></tr></table>
{expiry_html}<p style="{note}">{escape(copy.ignore)}</p>
<p style="{note}">{escape(fallback)}<br><a href="{href}" style="color:#0b7a5c;word-break:break-all">{href}</a></p>
</td></tr>
<tr><td style="padding:16px 28px;border-top:1px solid #e2e6ec;{font};font-size:12px;line-height:18px;color:#5b6673">{escape(reason)}</td></tr>
</table></td></tr></table></body></html>"""
    return Rendered(subject=copy.subject, html=html, text=text)
