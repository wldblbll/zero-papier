#!/bin/bash
# Compile l'outil de numérisation (Vision + Core Image, tout est dans macOS).
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p bin
swiftc -O scan/main.swift -o bin/zp-scan
echo "bin/zp-scan prêt"
