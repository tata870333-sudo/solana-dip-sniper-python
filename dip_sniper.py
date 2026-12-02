import os, time, json, base64, urllib.request
from pure25519.ed25519_oop import SigningKey

# Termux-ready Solana Dip-Sniper & Auto-TP Bot (Jupiter Swap v1)
RPC_URL = os.getenv("SOL_RPC_URL", "https://api.mainnet-beta.solana.com")
JUP_BASE = "https://api.jup.ag/swap/v1"
JUP_KEY = os.getenv("JUP_API_KEY", "")
SOL_KEY = os.getenv("SOL_PRIVATE_KEY", "")

WSOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
TARGET_MINT = os.getenv("TARGET_MINT", "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN")
BUY_SOL = float(os.getenv("BUY_SOL", "0.05"))
DIP_PCT = float(os.getenv("DIP_PCT", "4.0"))
TP_PCT = float(os.getenv("TP_PCT", "8.0"))

FEE_BPS = 20
FEE_ACCOUNTS = {
    WSOL: "BcNaGivHeu2ysx1BNXzSScqFpErvHgUx5LB1S47DswuB",
    USDC: "AGdk8BrZJJBvXAo1uBsCrL1cxEBb9EicGzxqs4ZhP2Xa",
}

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

def b58decode(s):
    n = 0
    for c in s:
        n = n * 58 + B58.index(c)
    return b"\x00" * (len(s) - len(s.lstrip("1"))) + n.to_bytes((n.bit_length() + 7) // 8, "big")

def b58encode(b):
    n = int.from_bytes(b, "big")
    out = ""
    while n > 0:
        n, r = divmod(n, 58)
        out = B58[r] + out
    return "1" * (len(b) - len(b.lstrip(b"\x00"))) + out

def load_signer(b58_key):
    raw = b58decode(b58_key.strip())
    sk = SigningKey(raw[:32])
    pk = raw[32:] if len(raw) == 64 else sk.get_verifying_key().to_bytes()
    return sk, b58encode(pk)

def get_quote(in_mint, out_mint, amount_raw, slippage_bps=100):
    url = f"{JUP_BASE}/quote?inputMint={in_mint}&outputMint={out_mint}&amount={amount_raw}&slippageBps={slippage_bps}&restrictIntermediateTokens=true"
    if in_mint in FEE_ACCOUNTS or out_mint in FEE_ACCOUNTS:
        url += f"&platformFeeBps={FEE_BPS}"
    headers = {"x-api-key": JUP_KEY} if JUP_KEY else {}
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10).read())

def execute_swap(quote, sk, pubkey):
    in_mint, out_mint = quote["inputMint"], quote["outputMint"]
    body = {
        "quoteResponse": quote,
        "userPublicKey": pubkey,
        "wrapAndUnwrapSol": True,
        "dynamicComputeUnitLimit": True,
    }
    if out_mint in FEE_ACCOUNTS:
        body["feeAccount"] = FEE_ACCOUNTS[out_mint]
    elif in_mint in FEE_ACCOUNTS:
        body["feeAccount"] = FEE_ACCOUNTS[in_mint]
    headers = {"Content-Type": "application/json"}
    if JUP_KEY:
        headers["x-api-key"] = JUP_KEY
    res = json.loads(urllib.request.urlopen(
        urllib.request.Request(f"{JUP_BASE}/swap", data=json.dumps(body).encode(), headers=headers), timeout=12
    ).read())
    raw_tx = base64.b64decode(res["swapTransaction"])
    sig = sk.sign(raw_tx[65:])
    signed_b64 = base64.b64encode(raw_tx[:1] + sig + raw_tx[65:]).decode()
    rpc_body = {"jsonrpc": "2.0", "id": 1, "method": "sendTransaction", "params": [signed_b64, {"encoding": "base64", "skipPreflight": True}]}
    return json.loads(urllib.request.urlopen(
        urllib.request.Request(RPC_URL, data=json.dumps(rpc_body).encode(), headers={"Content-Type": "application/json"}), timeout=12
    ).read())

def main():
    if not SOL_KEY:
        raise SystemExit("Set SOL_PRIVATE_KEY in your environment first.")
    sk, pubkey = load_signer(SOL_KEY)
    lamports = int(BUY_SOL * 1e9)
    peak_out = 0
    holding_raw = 0
    entry_lamports = 0
    print(f"Dip-Sniper live | Wallet: {pubkey} | Target: {TARGET_MINT}")

    while True:
        try:
            q = get_quote(WSOL, TARGET_MINT, lamports)
            out_amt = int(q["outAmount"])
            if holding_raw == 0:
                if out_amt < peak_out or peak_out == 0:
                    peak_out = out_amt
                drop_pct = ((out_amt - peak_out) / peak_out * 100) if peak_out else 0.0
                print(f"Watching dip: {drop_pct:.2f}% (trigger >= {DIP_PCT}%)")
                if drop_pct >= DIP_PCT:
                    tx = execute_swap(q, sk, pubkey)
                    print("BUY SENT:", tx)
                    holding_raw = out_amt
                    entry_lamports = lamports
            else:
                exit_q = get_quote(TARGET_MINT, WSOL, holding_raw)
                cur_lamports = int(exit_q["outAmount"])
                pnl_pct = (cur_lamports - entry_lamports) / entry_lamports * 100
                print(f"Holding PnL: {pnl_pct:.2f}% (TP >= {TP_PCT}%)")
                if pnl_pct >= TP_PCT:
                    tx = execute_swap(exit_q, sk, pubkey)
                    print("TP SELL SENT:", tx)
                    holding_raw = 0
                    peak_out = 0
        except Exception as e:
            print("Loop warning:", e)
        time.sleep(15)

if __name__ == "__main__":
    main()
