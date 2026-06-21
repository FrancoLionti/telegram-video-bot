#!/usr/bin/env bash
cd "$(dirname "$0")" || exit 1

echo "====================================="
echo " VideoBot - Telegram Audio Converter"
echo "====================================="
echo ""

if [ ! -f .env ]; then
    echo "ERROR: No existe .env"
    echo "Copiá .env.example a .env y pone tu token"
    exit 1
fi

source .env
python3 bot.py

echo ""
echo "Bot cerrado."
