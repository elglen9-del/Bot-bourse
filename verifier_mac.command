#!/bin/bash
cd "$(dirname "$0")"
python3 scanner.py --verifier
read -p "Appuie sur Entrée pour fermer"
