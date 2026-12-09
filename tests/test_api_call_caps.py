"""Every literal `api.x(N)` call anywhere in the frontend must sit inside the API's Query(ge, le) for that parameter.

WHY: a call above the cap gets a 422 that the UI swallows into a blank panel or a missing sheet. It happened twice:
the yields slope chart (asked 120 months, cap 60; blank 28-Oct..7-Dec-2026) and 'Export all' (flows(120) vs cap 24,
omoTransactions/omoOutstanding(3650) vs cap 365: three sheets could never be included, found 09-Dec-2026). The old
guard read ONE page for ONE call; this one scans app/, components/ and lib/ against every router."""
import ast, pathlib, re

ROOT = pathlib.Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend"

# `name: (param = 90) => get<T>("/api/x", { param })`  or  `name: (param = 26) => get<T>(`/api/x?param=${param}`)`
GETTER = re.compile(r"^\s+(\w+):\s+\((\w+) = (\d+)\)\s*=>\s*get<[^>]*>\([\"`](/api/[\w/-]+)")


def _getters():
    out = {}
    for line in (FRONT / "lib/api.ts").read_text(encoding="utf-8").splitlines():
        m = GETTER.match(line)
        if m:
            name, param, default, path = m.groups()
            out[name] = (param, int(default), path)
    return out


def _route_caps():
    """{(full path, param): (ge, le)} from every router mounted in api/main.py."""
    main = (ROOT / "api/main.py").read_text(encoding="utf-8")
    caps = {}
    for mod, prefix in re.findall(r"include_router\((\w+)\.router,\s*prefix=\"([^\"]+)\"", main):
        tree = ast.parse((ROOT / f"api/routers/{mod}.py").read_text(encoding="utf-8"))
        for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
            for dec in fn.decorator_list:
                if not (isinstance(dec, ast.Call) and getattr(dec.func, "attr", "") == "get" and dec.args
                        and isinstance(dec.args[0], ast.Constant)):
                    continue
                path = prefix + dec.args[0].value
                args = fn.args.args[-len(fn.args.defaults):] if fn.args.defaults else []
                for arg, default in zip(args, fn.args.defaults):
                    if isinstance(default, ast.Call) and getattr(default.func, "id", "") == "Query":
                        kw = {k.arg: k.value.value for k in default.keywords
                              if k.arg in ("ge", "le") and isinstance(k.value, ast.Constant)}
                        caps[(path, arg.arg)] = (kw.get("ge"), kw.get("le"))
    return caps


def _literal_calls(names):
    pat = re.compile(r"\bapi\.(" + "|".join(names) + r")\((\d+)\)")
    for f in list(FRONT.glob("app/**/*.ts*")) + list(FRONT.glob("components/**/*.ts*")) + list(FRONT.glob("lib/**/*.ts*")):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            for m in pat.finditer(line):
                yield f"{f.relative_to(ROOT).as_posix()}:{i}", m.group(1), int(m.group(2))


def test_every_literal_api_call_and_default_is_inside_the_route_cap():
    getters, caps = _getters(), _route_caps()
    assert len(getters) >= 15, getters            # the parser still recognises api.ts (cannot pass vacuously)
    bad, checked = [], 0
    calls = [("frontend/lib/api.ts (default)", n, d) for n, (_, d, _) in getters.items()]
    calls += list(_literal_calls(getters))
    for where, name, n in calls:
        param, _, path = getters[name]
        assert (path, param) in caps, f"{name}: no Query for {param} on {path}"
        ge, le = caps[(path, param)]
        checked += 1
        if (ge is not None and n < ge) or (le is not None and n > le):
            bad.append(f"{where} api.{name}({n}) outside [{ge}, {le}] of {path}?{param}")
    assert checked > len(getters), "no call sites found: the scanner is broken"
    assert not bad, "\n".join(bad)


def test_export_all_reaches_every_dataset_it_names():
    # The three sheets the 09-Dec audit found permanently missing must be asked within the caps above.
    src = (FRONT / "components/terminal/ExportAll.tsx").read_text(encoding="utf-8")
    assert re.search(r"api\.omoTransactions\(\d+\)", src) and re.search(r"api\.flows\(\d+\)", src)
    assert re.search(r"api\.omoOutstanding\(\d+\)", src)


def test_every_page_link_the_api_emits_is_a_real_route():
    # WHY: the API deploys apart from the frontend, so a typo'd link (insights '/call-money', 404 until 09-Dec-2026) is
    # invisible to tsc and to test_navigation. Every "href": "/x" an API router emits must be frontend/app/x/page.tsx.
    hrefs = set()
    for f in (ROOT / "api/routers").glob("*.py"):
        hrefs |= set(re.findall(r"\"href\":\s*\"(/[^\"?#]*)", f.read_text(encoding="utf-8")))
    assert hrefs, "no API-emitted links found: the scanner is broken"
    missing = [h for h in sorted(hrefs) if not (FRONT / "app" / h.strip("/") / "page.tsx").exists()]
    assert not missing, missing
