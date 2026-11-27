#!/usr/bin/env bash
# histdata.com'dan ASCII M1 (1 dakikalik, BID) veri indirir.
# Kullanim:
#   tools/histdata_download.sh EURUSD 2023 2025          -> yillik dosyalar
#   tools/histdata_download.sh EURUSD 2026 2026 1 11     -> 2026 Ocak..Kasim (icinde bulunulan yil aylik yayinlanir)
set -u
PAIR=$(echo "$1" | tr '[:lower:]' '[:upper:]'); P=$(echo "$PAIR" | tr '[:upper:]' '[:lower:]')
FROM=$2; TO=$3; M1=${4:-}; M2=${5:-}; OUT=${OUT:-data/raw}
mkdir -p "$OUT"; CJ=$(mktemp)
get() {  # $1=yil $2=ay(bos olabilir)
  local y=$1 m=${2:-} F R DM TK
  if [ -n "$m" ]; then F="$OUT/${PAIR}_${y}$(printf %02d "$m").zip"; R=".../$P/$y/$m"; DM="$y$(printf %02d "$m")"
  else F="$OUT/${PAIR}_$y.zip"; DM="$y"; fi
  R="https://www.histdata.com/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/$P/$y${m:+/$m}"
  [ -s "$F" ] && unzip -tq "$F" >/dev/null 2>&1 && { echo "var: $F"; return; }
  TK=$(curl -s -m 30 -c "$CJ" "$R" | grep -oE 'name="tk" id="tk" value="[0-9a-f]+"' | head -1 | grep -oE '[0-9a-f]{32}')
  [ -z "$TK" ] && { echo "token yok: $PAIR $DM"; return; }
  curl -s -m 300 -b "$CJ" -e "$R" -X POST https://www.histdata.com/get.php \
    -d "tk=$TK&date=$y&datemonth=$DM&platform=ASCII&timeframe=M1&fxpair=$PAIR" -o "$F"
  if unzip -tq "$F" >/dev/null 2>&1; then echo "ok: $F ($(du -h "$F" | cut -f1))"; else echo "HATA: $PAIR $DM"; rm -f "$F"; fi
  sleep 1
}
for y in $(seq "$FROM" "$TO"); do
  if [ -n "$M1" ]; then for m in $(seq "$M1" "$M2"); do get "$y" "$m"; done; else get "$y"; fi
done
rm -f "$CJ"
