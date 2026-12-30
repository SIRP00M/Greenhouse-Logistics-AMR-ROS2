"""Static scan of ROS interfaces (topics, params) in the production nodes. Read-only."""
import ast, sys, pathlib
root = pathlib.Path(sys.argv[1])
for f in sorted(root.rglob("*.py")):
    if "backup" in f.name or "backups" in f.parts or "test" in f.parts or f.name.startswith(("setup","launch")) or "launch" in f.parts: continue
    try: t = ast.parse(f.read_text())
    except SyntaxError: continue
    out = []
    for n in ast.walk(t):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            a = n.func.attr
            if a in ("create_subscription", "create_publisher") and len(n.args) >= 2:
                try: out.append((a[7:10], ast.unparse(n.args[0]), ast.unparse(n.args[1])))
                except Exception: pass
            if a == "declare_parameter" and n.args:
                out.append(("par", ast.unparse(n.args[0]), ast.unparse(n.args[1]) if len(n.args) > 1 else ""))
    if out:
        print("##", f.relative_to(root))
        for k, a, b in out: print(f"  {k} {a} {b}")
