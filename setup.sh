#!/usr/bin/env bash
# CampusForge AI setup.
#   bash setup.sh          full setup (first time, or to change settings)
#   bash setup.sh --key    change only the Claude API key
# Secrets are typed on this server only, never shown on screen, and stored in .env (readable by root only).
set -uo pipefail
cd "$(dirname "$0")"
MODE=full
[ "${1:-}" = "--key" ] && MODE=key
L=en
printf '1) English\n2) العربية\n> '
read -r c || c=""
[ "${c:-}" = "2" ] && L=ar

say() { if [ "$L" = ar ]; then printf '%s\n' "$2"; else printf '%s\n' "$1"; fi; }
ask() {  # variable, English prompt, Arabic prompt, default
  local d="${4:-}" a
  if [ "$L" = ar ]; then printf '%s' "$3"; else printf '%s' "$2"; fi
  [ -n "$d" ] && printf ' [%s]' "$d"
  printf ': '
  read -r a || a=""
  printf -v "$1" '%s' "${a:-$d}"
}
ask_secret() {  # variable, English prompt, Arabic prompt
  local a
  if [ "$L" = ar ]; then printf '%s: ' "$3"; else printf '%s: ' "$2"; fi
  read -r -s a || a=""
  echo
  printf -v "$1" '%s' "$a"
}

command -v python3 >/dev/null || { say "python3 is required: apt install -y python3" "يلزم python3: apt install -y python3"; exit 1; }
[ -f .env.example ] || { say "Run this script inside the campusforge-platform folder." "شغّل هذا الملف من داخل مجلد campusforge-platform."; exit 1; }
TMPD=$(mktemp -d); chmod 700 "$TMPD"
trap 'rm -rf "$TMPD"' EXIT
cat > "$TMPD/env.py" <<'PY'
import os, re, sys
path = ".env"
src = path if os.path.exists(path) else ".env.example"
lines = open(src, encoding="utf-8").read().splitlines()
def parse(v):
    v = v.strip()
    return v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"" else v
if sys.argv[1] == "get":
    val = ""
    if os.path.exists(path):
        for ln in lines:
            if ln.startswith(sys.argv[2] + "="):
                val = parse(ln.split("=", 1)[1])
    print(val)
else:
    updates = {k[7:]: v for k, v in os.environ.items() if k.startswith("CF_SET_")}
    out, seen = [], set()
    for ln in lines:
        m = re.match(r"^([A-Z_][A-Z0-9_]*)=", ln)
        if m and m.group(1) in updates:
            out.append(m.group(1) + "='" + updates[m.group(1)] + "'")
            seen.add(m.group(1))
        else:
            out.append(ln)
    out += [k + "='" + v + "'" for k, v in updates.items() if k not in seen]
    os.umask(0o077)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    os.chmod(path, 0o600)
PY
cat > "$TMPD/models.py" <<'PY'
import json, sys
data = json.load(open(sys.argv[1])).get("data", [])
data.sort(key=lambda m: m.get("created_at") or "", reverse=True)
ids = [m.get("id", "") for m in data]
for key, family, current in (("CLAUDE_MODEL", "sonnet", sys.argv[2]), ("CLAUDE_MODEL_QUICK", "haiku", sys.argv[3]), ("CLAUDE_MODEL_COMPLEX", "opus", sys.argv[4])):
    if current not in ids:
        found = [i for i in ids if family in i]
        current = found[0] if found else current
    print(key + "=" + current)
PY
envget() { python3 "$TMPD/env.py" get "$1"; }
random_hex() { openssl rand -hex "$1" 2>/dev/null || python3 -c "import secrets,sys; print(secrets.token_hex(int(sys.argv[1])))" "$1"; }

check_key() {  # 0 accepted, 1 rejected, 2 could not check
  command -v curl >/dev/null || return 2
  printf 'x-api-key: %s\nanthropic-version: 2023-06-01\n' "$1" > "$TMPD/h"
  local code
  code=$(curl -sS -m 20 -o "$TMPD/models.json" -w '%{http_code}' -H @"$TMPD/h" 'https://api.anthropic.com/v1/models?limit=100' 2>/dev/null || echo 000)
  rm -f "$TMPD/h"
  case "$code" in 200) return 0 ;; 401|403) return 1 ;; *) return 2 ;; esac
}

KEY_FINAL="$(envget ANTHROPIC_API_KEY)"
KEY_OK=0
claude_step() {
  local current="$KEY_FINAL" key tries=0 r
  echo
  say "Claude features (extraction, worldwide discovery with live web search, real components) need a Claude API key." "ميزات Claude (الاستخراج، والاكتشاف الدولي ببحث مباشر في الويب، والمكونات الحقيقية) تحتاج مفتاح Claude API."
  [ -n "$current" ] && say "A key is already saved. Press Enter to keep it." "يوجد مفتاح محفوظ. اضغط Enter للإبقاء عليه."
  while :; do
    ask_secret key "Paste the key here (it stays hidden; Enter to skip)" "الصق المفتاح هنا (يبقى مخفيًا؛ Enter للتخطي)"
    key="$(printf '%s' "$key" | tr -d '[:space:]')"
    if [ -z "$key" ]; then KEY_FINAL="$current"; return; fi
    case "$key" in *"'"*|*'"'*) say "That does not look like a key." "هذا لا يبدو مفتاحًا."; continue ;; esac
    check_key "$key"; r=$?
    if [ $r -eq 0 ]; then
      say "Anthropic accepted the key." "قبلت Anthropic المفتاح."
      KEY_FINAL="$key"; KEY_OK=1; return
    elif [ $r -eq 1 ]; then
      say "Anthropic rejected this key. Copy it again from console.anthropic.com." "رفضت Anthropic هذا المفتاح. انسخه مجددًا من console.anthropic.com."
      tries=$((tries + 1))
      if [ $tries -ge 3 ]; then KEY_FINAL="$current"; return; fi
    else
      say "Could not reach Anthropic to check the key. It will be saved anyway." "تعذّر الاتصال بـ Anthropic للتحقق من المفتاح، وسيُحفظ على أي حال."
      KEY_FINAL="$key"; return
    fi
  done
}

if [ "$MODE" = full ]; then
  echo
  say "CampusForge AI setup. Press Enter to keep the value shown in brackets." "إعداد CampusForge AI. اضغط Enter للإبقاء على القيمة الظاهرة بين القوسين."
  while :; do
    ask DOMAIN "Domain name for the platform (e.g. campusforge.example.edu)" "اسم النطاق للمنصة (مثل campusforge.example.edu)" "$(envget DOMAIN)"
    DOMAIN="${DOMAIN#http://}"; DOMAIN="${DOMAIN#https://}"; DOMAIN="${DOMAIN%%/*}"
    case "$DOMAIN" in ""|*" "*|*"'"*|campusforge.example.edu) say "Enter your real domain name." "أدخل اسم نطاقك الحقيقي." ;; *) break ;; esac
  done
  ask INSTITUTION_NAME "University or institution name" "اسم الجامعة أو المؤسسة" "$(envget INSTITUTION_NAME)"
  v="$(envget ADMIN_NAME)"; ask ADMIN_NAME "Administrator's name" "اسم المسؤول" "${v:-Administrator}"
  while :; do
    v="$(envget ADMIN_EMAIL)"; [ "$v" = "admin@example.edu" ] && v=""
    ask ADMIN_EMAIL "Administrator's email" "بريد المسؤول" "$v"
    case "$ADMIN_EMAIL" in *@*.*) case "$ADMIN_EMAIL" in *" "*|*"'"*) ;; *) break ;; esac ;; esac
    say "Enter a valid email address." "أدخل بريدًا إلكترونيًا صحيحًا."
  done
  OLDPW="$(envget ADMIN_PASSWORD)"; [ "$OLDPW" = "choose-a-long-password" ] && OLDPW=""
  while :; do
    if [ -n "$OLDPW" ]; then
      ask_secret ADMIN_PASSWORD "Administrator password (Enter keeps the current one)" "كلمة مرور المسؤول (Enter للإبقاء على الحالية)"
      [ -z "$ADMIN_PASSWORD" ] && { ADMIN_PASSWORD="$OLDPW"; break; }
    else
      ask_secret ADMIN_PASSWORD "Administrator password (at least 8 characters)" "كلمة مرور المسؤول (8 أحرف على الأقل)"
    fi
    if [ ${#ADMIN_PASSWORD} -lt 8 ]; then say "Use at least 8 characters." "استخدم 8 أحرف على الأقل."; continue; fi
    case "$ADMIN_PASSWORD" in *"'"*) say "Do not use the ' character." "لا تستخدم الرمز '."; continue ;; esac
    ask_secret PW2 "Type the password again" "أعد كتابة كلمة المرور"
    [ "$ADMIN_PASSWORD" = "$PW2" ] && break
    say "The two passwords are different." "كلمتا المرور مختلفتان."
  done
  v="$(envget ALLOWED_EMAIL_DOMAINS)"; [ "$v" = "example.edu" ] && v=""
  ask ALLOWED "Email domains allowed to create accounts, separated by commas (enter - for anyone)" "نطاقات البريد المسموح لها بإنشاء حسابات، مفصولة بفواصل (أدخل - للسماح للجميع)" "${v:-${ADMIN_EMAIL#*@}}"
  [ "$ALLOWED" = "-" ] && ALLOWED=""
  v="$(envget AUTO_APPROVE_SIGNUPS)"; [ "$v" = "false" ] && v=n || v=y
  ask AUTO "Can new accounts sign in without your approval? (y/n)" "هل يدخل أصحاب الحسابات الجديدة دون موافقتك؟ (y/n)" "$v"
  case "$AUTO" in n|N|no|لا) AUTO=false ;; *) AUTO=true ;; esac
  claude_step
  PGPW="$(envget POSTGRES_PASSWORD)"
  case "$PGPW" in ""|change-me-letters-and-digits) PGPW="$(random_hex 16)" ;; esac
  SKEY="$(envget SECRET_KEY)"; [ -z "$SKEY" ] && SKEY="$(random_hex 32)"
  export CF_SET_DOMAIN="$DOMAIN" CF_SET_INSTITUTION_NAME="${INSTITUTION_NAME//\'/}" CF_SET_ADMIN_NAME="${ADMIN_NAME//\'/}" CF_SET_ADMIN_EMAIL="$ADMIN_EMAIL" \
    CF_SET_ADMIN_PASSWORD="$ADMIN_PASSWORD" CF_SET_ALLOWED_EMAIL_DOMAINS="${ALLOWED// /}" CF_SET_AUTO_APPROVE_SIGNUPS="$AUTO" \
    CF_SET_POSTGRES_PASSWORD="$PGPW" CF_SET_SECRET_KEY="$SKEY" CF_SET_COOKIE_SECURE=true
else
  claude_step
fi

export CF_SET_ANTHROPIC_API_KEY="$KEY_FINAL"
if [ $KEY_OK -eq 1 ] && [ -s "$TMPD/models.json" ]; then
  while IFS='=' read -r k val; do [ -n "$val" ] && export "CF_SET_$k=$val"; done < <(python3 "$TMPD/models.py" "$TMPD/models.json" "$(envget CLAUDE_MODEL)" "$(envget CLAUDE_MODEL_QUICK)" "$(envget CLAUDE_MODEL_COMPLEX)")
  say "Claude models: ${CF_SET_CLAUDE_MODEL:-?}, ${CF_SET_CLAUDE_MODEL_QUICK:-?}, ${CF_SET_CLAUDE_MODEL_COMPLEX:-?}" "نماذج Claude: ${CF_SET_CLAUDE_MODEL:-?}، ${CF_SET_CLAUDE_MODEL_QUICK:-?}، ${CF_SET_CLAUDE_MODEL_COMPLEX:-?}"
fi
python3 "$TMPD/env.py" set
echo
say "Settings saved in .env (only root can read it)." "حُفظت الإعدادات في ملف .env (لا يقرؤه إلا المستخدم root)."

if ! command -v docker >/dev/null; then
  ask INST "Docker is not installed. Install it now? (y/n)" "Docker غير مثبّت. هل تريد تثبيته الآن؟ (y/n)" "y"
  case "$INST" in y|Y|yes|نعم) curl -fsSL https://get.docker.com | sh || { say "Docker installation failed." "فشل تثبيت Docker."; exit 1; } ;;
    *) say "Install Docker, then run: docker compose up -d --build" "ثبّت Docker ثم نفّذ: docker compose up -d --build"; exit 0 ;; esac
fi
say "Starting the platform. The first start takes a few minutes." "جارٍ تشغيل المنصة. يستغرق التشغيل الأول بضع دقائق."
if [ "$MODE" = full ]; then docker compose up -d --build || exit 1; else docker compose up -d --force-recreate app || exit 1; fi
out=""
for _ in $(seq 1 60); do
  out=$(docker compose exec -T app python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/config').read().decode())" 2>/dev/null) && break
  sleep 3
done
if [ -z "$out" ]; then
  say "The platform did not answer yet. Check: docker compose logs app --tail 50" "لم تستجب المنصة بعد. راجع: docker compose logs app --tail 50"
  exit 1
fi
read -r AI WEB < <(python3 -c "import json,sys; d=json.loads(sys.argv[1]); print(d.get('ai'), d.get('webSearch'))" "$out")
D="$(envget DOMAIN)"
echo
say "The platform is running: https://$D" "المنصة تعمل: https://$D"
say "Sign in with: $(envget ADMIN_EMAIL)" "ادخل بالحساب: $(envget ADMIN_EMAIL)"
say "Students' page (share it with your students): https://$D/students" "صفحة الطلاب (شاركها مع طلابك): https://$D/students"
if [ "$AI" = "True" ]; then
  say "Claude features: on. Live web search: $([ "$WEB" = "True" ] && echo on || echo off). Web search is on for your organisation unless its administrator turned it off in the Claude Console. Check it in the platform under Admin > AI connection." "ميزات Claude: مفعّلة. البحث المباشر في الويب: $([ "$WEB" = "True" ] && echo مفعّل || echo غير مفعّل). والبحث في الويب مفعّل لمؤسستك ما لم يوقفه مسؤولها في Claude Console، وتتحقق منه في المنصة من «الإدارة» ثم «اتصال الذكاء الاصطناعي»."
else
  say "Claude features: off. Add a key later with: bash setup.sh --key" "ميزات Claude: غير مفعّلة. يمكنك إضافة مفتاح لاحقًا بالأمر: bash setup.sh --key"
fi
say "If the address does not open yet, the domain may still be propagating. Check: docker compose logs caddy" "إذا لم يفتح العنوان بعد فقد يكون ربط النطاق لم يكتمل. راجع: docker compose logs caddy"
