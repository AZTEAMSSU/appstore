import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

AAPT = os.environ.get("AAPT", r"C:\Android\Sdk\build-tools\34.0.0\aapt.exe")

def run_aapt(apk):
    out = subprocess.check_output([AAPT, "dump", "badging", apk], stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="ignore")
    return out

def parse_badging(text):
    info = {}
    m = re.search(r"package: name='([^']+)' versionCode='([^']*)' versionName='([^']*)'", text)
    if m:
        info["package"] = m.group(1)
        info["versionCode"] = m.group(2)
        info["versionName"] = m.group(3)
    m = re.search(r"application: label='([^']*)' icon='([^']*)'", text)
    if m:
        info["label"] = m.group(1)
        info["icon"] = m.group(2)
    else:
        m = re.search(r"application-label:'([^']*)'", text)
        if m:
            info["label"] = m.group(1)
        # fallback icon from application-icon-160
        m = re.search(r"application-icon-160:'([^']*)'", text)
        if m:
            info["icon"] = m.group(1)
    if "label" not in info:
        # application-label can use locale suffix
        m = re.search(r"application-label[^:]*:'([^']*)'", text)
        if m:
            info["label"] = m.group(1)
    return info

def safe_name(s):
    return re.sub(r"[^a-zA-Z0-9._-]", "_", s)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apps-dir", default="apps")
    parser.add_argument("--out-dir", default="public")
    parser.add_argument("--store-name", default="Minha Loja TV")
    parser.add_argument("--base-url", default="", help="Optional absolute base URL for catalog assets")
    parser.add_argument("--aapt", default=None, help="Path to aapt executable")
    parser.add_argument("--external", default="external-apps.json", help="JSON file with external app links")
    args = parser.parse_args()

    global AAPT
    if args.aapt:
        AAPT = args.aapt

    apps_dir = os.path.abspath(args.apps_dir)
    out_dir = os.path.abspath(args.out_dir)
    out_apps = os.path.join(out_dir, "apps")
    out_icons = os.path.join(out_dir, "icons")
    os.makedirs(out_apps, exist_ok=True)
    os.makedirs(out_icons, exist_ok=True)

    apps = []
    if not os.path.isdir(apps_dir):
        print("Pasta de apps nao encontrada:", apps_dir)
        sys.exit(1)

    for fn in sorted(os.listdir(apps_dir)):
        if not fn.lower().endswith(".apk"):
            continue
        apk_path = os.path.join(apps_dir, fn)
        print("Processando", fn)
        try:
            text = run_aapt(apk_path)
        except Exception as e:
            print("  Erro aapt:", e)
            continue
        info = parse_badging(text)
        pkg = info.get("package", safe_name(fn[:-4]))
        label = info.get("label", fn[:-4])
        version_name = info.get("versionName", "1.0")
        try:
            version_code = int(info.get("versionCode", "1"))
        except ValueError:
            version_code = 1
        icon_path = info.get("icon", "")

        # copy apk (skip if already in destination)
        out_apk_name = fn
        dest_apk = os.path.join(out_apps, out_apk_name)
        if os.path.abspath(apk_path) != os.path.abspath(dest_apk):
            shutil.copy2(apk_path, dest_apk)

        # extract icon
        icon_rel = ""
        if icon_path:
            try:
                with zipfile.ZipFile(apk_path) as z:
                    if icon_path in z.namelist():
                        ext = os.path.splitext(icon_path)[1] or ".png"
                        icon_fn = pkg + ext
                        with z.open(icon_path) as src, open(os.path.join(out_icons, icon_fn), "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        icon_rel = "icons/" + icon_fn
            except Exception as e:
                print("  Erro icone:", e)

        size = os.path.getsize(apk_path)
        entry = {
            "id": pkg,
            "name": label,
            "packageName": pkg,
            "versionName": version_name,
            "versionCode": version_code,
            "description": "",
            "icon": icon_rel,
            "apk": "apps/" + out_apk_name,
            "size": size
        }
        if args.base_url:
            if entry["icon"]:
                entry["icon"] = args.base_url.rstrip("/") + "/" + entry["icon"]
            entry["apk"] = args.base_url.rstrip("/") + "/" + entry["apk"]
        apps.append(entry)

    # Merge external links (optional)
    ext_path = args.external
    print("DEBUG external path:", ext_path, "exists:", os.path.exists(ext_path))
    if ext_path and os.path.exists(ext_path):
        try:
            with open(ext_path, "r", encoding="utf-8-sig") as f:
                ext_list = json.load(f)
            if isinstance(ext_list, dict):
                ext_list = ext_list.get("apps", [])
            print("DEBUG external entries:", len(ext_list))
            for e in ext_list:
                if not isinstance(e, dict):
                    continue
                pkg = e.get("packageName") or e.get("id") or ""
                new_ver = int(e.get("versionCode", 0) or 0)
                # If package already exists, replace only when new version is higher
                skip = False
                for i, a in enumerate(list(apps)):
                    if a.get("packageName") == pkg and pkg:
                        old_ver = int(a.get("versionCode", 0) or 0)
                        if new_ver >= old_ver:
                            apps.pop(i)
                        else:
                            skip = True
                        break
                if skip:
                    continue
                entry = {
                    "id": e.get("id", pkg),
                    "name": e.get("name", pkg),
                    "packageName": pkg,
                    "versionName": e.get("versionName", ""),
                    "versionCode": e.get("versionCode", 0),
                    "description": e.get("description", ""),
                    "icon": e.get("icon", ""),
                    "apk": e.get("apk", ""),
                    "size": e.get("size", 0)
                }
                if args.base_url and entry["apk"] and not str(entry["apk"]).startswith("http"):
                    entry["apk"] = args.base_url.rstrip("/") + "/" + str(entry["apk"]).lstrip("/")
                if args.base_url and entry["icon"] and not str(entry["icon"]).startswith("http"):
                    entry["icon"] = args.base_url.rstrip("/") + "/" + str(entry["icon"]).lstrip("/")
                apps.append(entry)
        except Exception as ex:
            print("Erro ao ler external:", ex)

    catalog = {
        "storeName": args.store_name,
        "apps": apps
    }
    out_catalog = os.path.join(out_dir, "catalog.json")
    with open(out_catalog, "w", encoding="utf-8") as f:
        json.dump(catalog, f, ensure_ascii=False, indent=2)
    print("Catalogo gerado em", out_catalog, "com", len(apps), "apps")

if __name__ == "__main__":
    main()
