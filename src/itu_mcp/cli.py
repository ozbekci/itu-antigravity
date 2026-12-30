"""CLI for managing ITU Keychain credentials, testing connectivity, and running the MCP server."""

from __future__ import annotations

import argparse
import getpass
import json
import sys

from . import __version__
from .auth import CookieStore, CredentialStore, ITUError, ITUSession
from .clients import CLIENTS, InstallError, build_spec, generic_config, install
from .config import DEFAULT_DOWNLOAD_DIR, MAIL_SEND_ENV, mail_send_enabled
from .mail import ITUMailClient
from .ninova import NinovaClient
from .obs import OBSClient
from .server import ITUMCPServer


def cmd_login(_args: argparse.Namespace) -> int:
    print("İTÜ MCP — Güvenli Kimlik Doğrulama Kurulumu")
    print("Bilgileriniz işletim sisteminizin Keychain/Keyring kasasında saklanır.\n")

    username = input("İTÜ Kullanıcı Adı (ör. soyad21 veya soyad21@itu.edu.tr): ").strip()
    if not username:
        print("Hata: Kullanıcı adı boş olamaz.", file=sys.stderr)
        return 1

    password = getpass.getpass("İTÜ Şifre (yazarken görünmez): ")
    if not password:
        print("Hata: Şifre boş olamaz.", file=sys.stderr)
        return 1

    store = CredentialStore()
    try:
        backend = store.save(username, password)
    except Exception as exc:
        print(f"Hata: Kimlik bilgileri kaydedilemedi: {exc}", file=sys.stderr)
        return 1

    print(f"\nKaydedildi! Backend: {backend} | Kullanıcı: {username}")
    print("Bağlantıyı doğrulamak için: `itu-mcp test`")
    return 0


def cmd_logout(_args: argparse.Namespace) -> int:
    CredentialStore().delete()
    CookieStore().clear()
    print("Kaydedilmiş İTÜ kimlik bilgileri ve çerez önbelleği temizlendi.")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    cred_status = CredentialStore().status()
    cookies = CookieStore()
    data = {
        "version": __version__,
        **cred_status,
        "cookie_cache": str(cookies.cookie_file),
        "cookie_cache_exists": cookies.cookie_file.exists(),
        "default_download_dir": str(DEFAULT_DOWNLOAD_DIR),
        "mail_send_enabled": mail_send_enabled(),
    }
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def cmd_import_cookies(args: argparse.Namespace) -> int:
    domain = args.domain.strip()
    print(f"'{domain}' için tarayıcı Cookie başlığını yapıştırın (ekranda görünmez):")
    cookie_header = getpass.getpass("Cookie header: ")
    if not cookie_header.strip():
        print("Hata: Boş çerez verisi.", file=sys.stderr)
        return 1
    count = CookieStore().import_cookie_header(domain, cookie_header)
    print(f"{domain} için {count} çerez kaydedildi ({CookieStore().cookie_file}).")
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    service = args.service
    ok = True

    if service in ("all", "mail"):
        print("[1/3] İTÜMail (IMAP) test ediliyor...")
        try:
            mail = ITUMailClient()
            msgs = mail.list_messages(limit=3)
            print(f"  OK — Son {len(msgs)} e-posta çekildi.")
        except Exception as exc:
            print(f"  HATA — {exc}")
            ok = False

    if service in ("all", "ninova"):
        print("[2/3] İTÜ Ninova (girisv3 SSO) test ediliyor...")
        try:
            with ITUSession() as session:
                courses = NinovaClient(session).list_courses()
            print(f"  OK — {len(courses)} ders bulundu.")
            for c in courses[:5]:
                print(f"    - {c['name']} ({c['url']})")
        except Exception as exc:
            print(f"  HATA — {exc}")
            ok = False

    if service in ("all", "obs"):
        print("[3/3] İTÜ OBS / Kepler (salt-okunur) test ediliyor...")
        try:
            with ITUSession() as session:
                profile = OBSClient(session).get_profile()
            print(f"  OK — Kaynak: {profile['source_url']} ({profile['format']})")
        except Exception as exc:
            print(f"  HATA — {exc}")
            ok = False

    return 0 if ok else 1


def cmd_debug(args: argparse.Namespace) -> int:
    with ITUSession() as session:
        if args.target == "ninova":
            url = args.path or "https://ninova.itu.edu.tr/Kampus1"
            resp = session.get(url)
            print(f"URL: {resp.url}\nStatus: {resp.status_code}\nLength: {len(resp.text)}\n")
            print(resp.text[:2500])
            return 0
        if args.target == "obs":
            result = OBSClient(session).inspect_endpoint(args.path)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
    return 1


def cmd_install(args: argparse.Namespace) -> int:
    spec = build_spec(enable_mail_send=args.enable_mail_send)
    ok = True
    for client in dict.fromkeys(args.clients):
        try:
            print(f"{client}: eklendi -> {install(client, spec)}")
        except InstallError as exc:
            print(f"{client}: HATA - {exc}", file=sys.stderr)
            ok = False
    print("Mail gönderme: " + ("açık" if args.enable_mail_send else "kapalı (açmak için --enable-mail-send)"))
    print("Değişikliğin görünmesi için uygulamayı yeniden başlatın.")
    return 0 if ok else 1


def cmd_config(args: argparse.Namespace) -> int:
    print(generic_config(build_spec(enable_mail_send=args.enable_mail_send)))
    return 0


def cmd_mcp(_args: argparse.Namespace) -> int:
    ITUMCPServer().serve_stdio()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="itu-mcp",
        description="MCP server for ITU Ninova, OBS, and ITUMail. Without arguments, runs the stdio server.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("login", help="Save ITU credentials securely in system Keychain/keyring")
    sub.add_parser("logout", help="Delete saved ITU credentials and cached cookies")
    sub.add_parser("status", help="Show credential and cache status")

    p_imp = sub.add_parser("import-cookies", help="Import browser Cookie header (2FA/CAPTCHA fallback)")
    p_imp.add_argument("--domain", default="ninova.itu.edu.tr", help="Target domain (default: ninova.itu.edu.tr)")

    p_test = sub.add_parser("test", help="Test live connectivity to ITUMail, Ninova, and OBS")
    p_test.add_argument("--service", choices=("all", "mail", "ninova", "obs"), default="all")

    p_dbg = sub.add_parser("debug", help="Inspect raw Ninova or OBS response for troubleshooting")
    p_dbg.add_argument("target", choices=("ninova", "obs"))
    p_dbg.add_argument("path", nargs="?", default=None)

    mail_help = f"Let agents send email with mail_send (off by default; sets {MAIL_SEND_ENV}=1)"
    p_ins = sub.add_parser("install", help="Add the server to one or more AI clients")
    p_ins.add_argument("clients", nargs="+", choices=tuple(CLIENTS), metavar="client", help=", ".join(CLIENTS))
    p_ins.add_argument("--enable-mail-send", action="store_true", help=mail_help)

    p_cfg = sub.add_parser("config", help="Print a JSON config for any other MCP client")
    p_cfg.add_argument("--enable-mail-send", action="store_true", help=mail_help)

    sub.add_parser("mcp", help="Run the MCP stdio server (default when a client starts itu-mcp)")
    return parser


def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass
    parser = build_parser()
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        # Clients launch a bare `itu-mcp` over a pipe; a person at a terminal wants help.
        if sys.stdin.isatty():
            parser.print_help()
            sys.exit(0)
        argv = ["mcp"]
    args = parser.parse_args(argv)

    handlers = {
        "login": cmd_login,
        "logout": cmd_logout,
        "status": cmd_status,
        "import-cookies": cmd_import_cookies,
        "test": cmd_test,
        "debug": cmd_debug,
        "install": cmd_install,
        "config": cmd_config,
        "mcp": cmd_mcp,
    }
    try:
        code = handlers[args.command](args)
    except ITUError as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
