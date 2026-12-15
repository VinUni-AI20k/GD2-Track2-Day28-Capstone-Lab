import argparse
import csv
import hashlib
import io
import random
from datetime import datetime, timedelta, timezone

REGIONS = ["Hà Nội", "TP. Hồ Chí Minh", "Đà Nẵng", "Hải Phòng", "Cần Thơ", "Bắc Ninh", "Đồng Nai", "Khánh Hòa"]
SEGMENT_CAP = {"sme": 400_000_000, "mid": 2_000_000_000, "enterprise": 10_000_000_000}
SEGMENT_CREDIT = {"sme": (50, 400), "mid": (300, 2_000), "enterprise": (1_000, 10_000)}
SEGMENT_ORDER = {"sme": (5, 120), "mid": (20, 600), "enterprise": (80, 2_500)}
SEGMENT_WEIGHTS = [("sme", 55), ("mid", 30), ("enterprise", 15)]
STATUS_WEIGHTS = [("active", 82), ("paused", 10), ("pending", 8)]
ORDER_STATUS_WEIGHTS = [("draft", 15), ("confirmed", 35), ("paid", 50)]
REQUEST_STATUS_WEIGHTS = [("submitted", 40), ("approved", 40), ("rejected", 20)]

PREFIXES = ["Công ty TNHH", "Công ty Cổ phần", "Công ty TNHH MTV", "Doanh nghiệp tư nhân"]
CORES = [
    "Thiết bị Văn phòng", "Thương mại Dịch vụ", "Giải pháp Văn phòng", "Phân phối Văn phòng phẩm",
    "Nội thất Văn phòng", "Công nghệ In ấn", "Máy văn phòng", "Đầu tư Thương mại", "Xuất nhập khẩu",
    "Dịch vụ Tổng hợp", "Vật tư Văn phòng", "Giấy và Mực in",
]
NAMES = [
    "An Phát", "Bình Minh", "Cát Tường", "Đại Việt", "Đông Á", "Gia Phú", "Hòa Bình", "Hưng Thịnh",
    "Hoàng Long", "Kim Ngân", "Lạc Hồng", "Minh Khang", "Nam Sơn", "Ngọc Lan", "Phú Quý", "Phúc Lộc",
    "Quang Minh", "Sao Mai", "Tân Tiến", "Thành Công", "Thiên Ân", "Trường Sơn", "Việt Hưng", "Vạn Xuân",
    "Hải Âu", "Hồng Hà", "Mekong", "Sông Hàn", "Tây Đô", "Kinh Bắc", "Phương Nam", "Ánh Dương",
]
REASONS = [
    "Mở rộng đơn hàng mùa cao điểm cuối năm",
    "Khách hàng thanh toán đúng hạn liên tục 6 tháng",
    "Ký hợp đồng cung cấp thiết bị cho chi nhánh mới",
    "Tăng quy mô mua máy in và vật tư quý tới",
    "Dự án trang bị nội thất văn phòng trụ sở mới",
    "Đề nghị của phòng kinh doanh khu vực",
]
BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)


def pick(rng, weighted):
    total = sum(w for _, w in weighted)
    x = rng.uniform(0, total)
    acc = 0
    for value, w in weighted:
        acc += w
        if x <= acc:
            return value
    return weighted[-1][0]


def ts(rng, max_days=330):
    return (BASE_TIME + timedelta(seconds=rng.randrange(max_days * 86400))).isoformat()


def generate(seed, accounts=200, orders=2000, requests=300):
    rng = random.Random(seed)
    used_names = set()
    acc_rows = []
    for i in range(accounts):
        segment = pick(rng, SEGMENT_WEIGHTS)
        while True:
            name = f"{rng.choice(PREFIXES)} {rng.choice(CORES)} {rng.choice(NAMES)}"
            if name not in used_names:
                used_names.add(name)
                break
        lo, hi = SEGMENT_CREDIT[segment]
        credit = min(rng.randint(lo, hi) * 1_000_000, SEGMENT_CAP[segment])
        acc_rows.append({
            "id": f"C-{1001 + i}",
            "display_name": name,
            "region": REGIONS[i % len(REGIONS)] if i < len(REGIONS) else rng.choice(REGIONS),
            "segment": segment,
            "status": pick(rng, STATUS_WEIGHTS),
            "credit_vnd": credit,
            "updated_at": ts(rng),
        })
    order_rows = []
    for i in range(orders):
        acc = rng.choice(acc_rows)
        lo, hi = SEGMENT_ORDER[acc["segment"]]
        order_rows.append({
            "id": f"O-{100001 + i}",
            "account_id": acc["id"],
            "amount_vnd": rng.randint(lo, hi) * 1_000_000,
            "status": pick(rng, ORDER_STATUS_WEIGHTS),
            "updated_at": ts(rng),
        })
    req_rows = []
    for i in range(requests):
        acc = rng.choice(acc_rows)
        cap = SEGMENT_CAP[acc["segment"]]
        step = max(1, (cap // 1_000_000) // 10)
        req_rows.append({
            "id": f"R-{100001 + i}",
            "account_id": acc["id"],
            "requested_vnd": rng.randint(1, 10) * step * 1_000_000,
            "reason": rng.choice(REASONS),
            "status": pick(rng, REQUEST_STATUS_WEIGHTS),
            "idempotency_key": f"seed-{seed}-{rng.getrandbits(64):016x}",
            "updated_at": ts(rng),
        })
    return {"accounts": acc_rows, "orders": order_rows, "credit_requests": req_rows}


def to_csv(rows):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render(data):
    files = {name: to_csv(rows) for name, rows in data.items()}
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode())
        digest.update(files[name].encode())
    return files, digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=28)
    parser.add_argument("--out")
    args = parser.parse_args()
    files, checksum = render(generate(args.seed))
    if args.out:
        import pathlib
        out = pathlib.Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            (out / f"{name}.csv").write_text(content, encoding="utf-8")
    print(f"seed={args.seed} sha256={checksum}")


if __name__ == "__main__":
    main()
