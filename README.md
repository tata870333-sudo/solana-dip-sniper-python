# Solana Dip-Sniper & Auto-TP Bot (Python / Termux)

Lightweight Solana dip-buying and take-profit bot in pure Python for Termux and Linux VPS, powered by Jupiter Swap v1.

## Quick Start

    pkg install python -y && pip install pure25519
    export SOL_PRIVATE_KEY="YOUR_BASE58_PRIVATE_KEY"
    export TARGET_MINT="JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
    export BUY_SOL="0.05"
    export DIP_PCT="4.0"
    export TP_PCT="8.0"
    python3 dip_sniper.py

- Web Swap Terminal: https://web-rosy-five-czezijxz7z.vercel.app
- Fee Transparency: Includes a 0.20% (20 bps) integrator routing fee on supported SOL/USDC pairs.
