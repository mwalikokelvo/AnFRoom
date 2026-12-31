import sys

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "backup-verify":
        from .backup_verify import main
        raise SystemExit(main(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "relay":
        from .relay_client import main
        raise SystemExit(main(sys.argv[2:]))
    from .server import serve
    serve()
