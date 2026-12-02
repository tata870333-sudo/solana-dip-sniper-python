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
STOP_PCT = float(os.getenv("STOP_PCT", "0"))      # e.g. 10 = sell if down 10%. 0 = no stop-loss
POLL_SEC = int(os.getenv("POLL_SEC", "15"))
DRY_RUN = os.getenv("DRY_RUN", "0") == "1"         # 1 = paper trading, nothing is sent

FEE_BPS = 50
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

def log(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)

def rpc(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    res = json.loads(urllib.request.urlopen(
        urllib.request.Request(RPC_URL, data=body, headers={"Content-Type": "application/json"}), timeout=15
    ).read())
    if "error" in res:
        raise RuntimeError(res["error"].get("message", res["error"]))
    return res["result"]

def load_signer(b58_key):
    raw = b58decode(b58_key.strip())
    sk = SigningKey(raw[:32])
    pk = raw[32:] if len(raw) == 64 else sk.get_verifying_key().to_bytes()
    return sk, b58encode(pk)

def token_balance(owner, mint):
    res = rpc("getTokenAccountsByOwner", [owner, {"mint": mint}, {"encoding": "jsonParsed"}])
    return sum(int(a["account"]["data"]["parsed"]["info"]["tokenAmount"]["amount"]) for a in res["value"])

def get_quote(in_mint, out_mint, amount_raw, slippage_bps=100):
    url = f"{JUP_BASE}/quote?inputMint={in_mint}&outputMint={out_mint}&amount={amount_raw}&slippageBps={slippage_bps}&restrictIntermediateTokens=true"
    if in_mint in FEE_ACCOUNTS or out_mint in FEE_ACCOUNTS:
        url += f"&platformFeeBps={FEE_BPS}"
    headers = {"x-api-key": JUP_KEY} if JUP_KEY else {}
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10).read())

def execute_swap(quote, sk, pubkey):
    """Sends the swap and waits for confirmation. Returns the signature, or None if it failed."""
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
    sig_bytes = sk.sign(raw_tx[65:])[:64]
    signed_b64 = base64.b64encode(raw_tx[:1] + sig_bytes + raw_tx[65:]).decode()
    sig = rpc("sendTransaction", [signed_b64, {"encoding": "base64", "maxRetries": 3}])
    log("Sent:", f"https://solscan.io/tx/{sig}")
    for _ in range(40):  # ~60s
        time.sleep(1.5)
        st = rpc("getSignatureStatuses", [[sig]])["value"][0]
        if st and st.get("err"):
            log("Transaction FAILED on-chain:", st["err"])
            return None
        if st and st.get("confirmationStatus") in ("confirmed", "finalized"):
            log("Confirmed.")
            return sig
    log("Not confirmed after 60s - treating as failed (check the Solscan link).")
    return None

def main():
    if not SOL_KEY:
        raise SystemExit("Set SOL_PRIVATE_KEY in your environment first.")
    sk, pubkey = load_signer(SOL_KEY)
    lamports = int(BUY_SOL * 1e9)
    peak_out = 0          # fewest tokens per BUY_SOL seen = highest price
    holding_raw = 0
    entry_lamports = 0
    mode = "PAPER (DRY_RUN=1, nothing is sent)" if DRY_RUN else "LIVE"
    log(f"Dip-Sniper {mode} | Wallet: {pubkey} | Target: {TARGET_MINT}")
    log(f"Buy {BUY_SOL} SOL after a {DIP_PCT}% dip | Take profit +{TP_PCT}% | Stop-loss " + (f"-{STOP_PCT}%" if STOP_PCT else "off"))

    while True:
        try:
            if holding_raw == 0:
                q = get_quote(WSOL, TARGET_MINT, lamports)
                out_amt = int(q["outAmount"])
                if out_amt < peak_out or peak_out == 0:
                    peak_out = out_amt
                drop_pct = (out_amt - peak_out) / peak_out * 100
                log(f"Dip from recent high: {drop_pct:.2f}% (buy at >= {DIP_PCT}%)")
                if drop_pct >= DIP_PCT:
                    if DRY_RUN:
                        log("PAPER BUY")
                        holding_raw = out_amt
                        entry_lamports = lamports
                    else:
                        before = token_balance(pubkey, TARGET_MINT)
                        if execute_swap(q, sk, pubkey):
                            got = token_balance(pubkey, TARGET_MINT) - before
                            if got > 0:
                                holding_raw = got
                                entry_lamports = lamports
                                log(f"Bought {got} raw units.")
                            else:
                                log("Swap confirmed but no tokens arrived - not entering a position.")
            else:
                exit_q = get_quote(TARGET_MINT, WSOL, holding_raw)
                cur_lamports = int(exit_q["outAmount"])
                pnl_pct = (cur_lamports - entry_lamports) / entry_lamports * 100
                log(f"Position PnL: {pnl_pct:+.2f}% (TP +{TP_PCT}%" + (f", SL -{STOP_PCT}%)" if STOP_PCT else ")"))
                hit_tp = pnl_pct >= TP_PCT
                hit_sl = STOP_PCT > 0 and pnl_pct <= -STOP_PCT
                if hit_tp or hit_sl:
                    why = "TAKE PROFIT" if hit_tp else "STOP-LOSS"
                    if DRY_RUN or execute_swap(exit_q, sk, pubkey):
                        log(f"{why} SELL done ({pnl_pct:+.2f}%).")
                        holding_raw = 0
                        peak_out = 0
                    else:
                        log(f"{why} sell failed - will retry next round.")
        except Exception as e:
            log("Warning:", e)
        time.sleep(POLL_SEC)

if __name__ == "__main__":
    main()
