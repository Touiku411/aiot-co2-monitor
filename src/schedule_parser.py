"""Parse explicit time expressions deterministically; use Ollama for device intent."""
import re
import unicodedata
from datetime import datetime, timedelta

from .control_llm import parse_control
from .scheduler import TAIPEI, MAX_AHEAD_SECONDS

NUM = r"[0-9零〇一二兩三四五六七八九十百千]+"
CN = dict(zip("零一二三四五六七八九", range(10)))
CN.update({"〇": 0, "兩": 2})
UNITS = {"十": 10, "百": 100, "千": 1000}
REL = re.compile(
    rf"(?P<half>半(?:個)?小時後)|(?P<n>{NUM})(?:個)?(?P<unit>分鐘|分|小時|鐘頭|秒|天)(?:之|以)?後"
)
DAY = r"今天|今日|明天|明日|後天|今晚|今早|明早|明晚"
PERIOD = r"凌晨|清晨|早上|上午|中午|下午|傍晚|晚上"
DATE_TIME = re.compile(r"(?P<date>\d{4}-\d{2}-\d{2})[ T]?(?P<h>\d{1,2}):(?P<m>\d{2})")
CLOCK = re.compile(rf"(?P<day>{DAY})?(?P<period>{PERIOD})?(?P<h>\d{{1,2}}):(?P<m>\d{{2}})")
CN_CLOCK = re.compile(
    rf"(?P<day>{DAY})?(?P<period>{PERIOD})?(?P<h>{NUM})(?:點|時)(?:(?P<half>半)|(?P<m>{NUM})分)?"
)
AMBIGUOUS = re.compile(
    r"預約|預訂|定時|排程|稍後|晚點|等一下|一會|過一會|等會|以後|之後|"
    r"明天|明日|後天|今天|今日|今晚|今早|明早|明晚|凌晨|早上|上午|下午|"
    r"中午|傍晚|晚上|晚間|清晨|午夜|每(?:天|週|周|月|隔)|星期|下週|下周|下個月|下班|回家前|"
    rf"(?:再過|過|等|等待){NUM}(?:個)?(?:秒|分鐘|分|小時|鐘頭|天)|"
    rf"{NUM}(?:秒|分鐘|分|小時|鐘頭|天)後|\d{{1,2}}:|{NUM}(?:點|時)|\d{{4}}-\d{{2}}-\d{{2}}"
)


def _number(value):
    if value.isascii() and value.isdigit():
        return int(value)
    if all(c in CN for c in value):
        return int("".join(str(CN[c]) for c in value))
    total = 0
    digit = None
    last_unit = 10000
    for char in value:
        if char in CN:
            if digit is not None and digit != 0:
                raise ValueError("無效的中文時間數字")
            digit = CN[char]
        elif char in UNITS and UNITS[char] < last_unit:
            unit = UNITS[char]
            total += (digit if digit is not None else 1) * unit
            digit = None
            last_unit = unit
        else:
            raise ValueError("無效的中文時間數字")
    return total + (digit or 0)


def _clock_time(groups, now, *, chinese=False):
    hour = _number(groups["h"])
    minute = 30 if groups.get("half") else _number(groups.get("m") or "0")
    day = groups.get("day") or "今天"
    period = groups.get("period")
    if day in ("今晚", "明晚"):
        period = period or "晚上"
    elif day in ("今早", "明早"):
        period = period or "早上"
    if period:
        if not 1 <= hour <= 12:
            raise ValueError("時段搭配的時鐘請使用 1 至 12 點")
        if period in ("下午", "傍晚", "晚上", "中午"):
            if period in ("晚上", "傍晚") and hour == 12:
                raise ValueError("跨日午夜請明確指定日期及 00:00")
            hour = hour % 12 + 12
        else:
            hour %= 12
    elif chinese and 1 <= hour <= 12:
        raise ValueError("請指定早上或晚上，或使用 24 小時制，例如 19:00")
    days = 2 if day == "後天" else 1 if day in ("明天", "明日", "明早", "明晚") else 0
    date = now.date() + timedelta(days=days)
    if groups.get("date"):
        date = datetime.strptime(groups["date"], "%Y-%m-%d").date()
    return datetime(date.year, date.month, date.day, hour, minute, tzinfo=TAIPEI)


def extract_schedule(command, *, now=None):
    """Return (action-only text, explicit Taipei timestamp or None)."""
    now = datetime.now(TAIPEI) if now is None else now.astimezone(TAIPEI)
    if not isinstance(command, str) or not 1 <= len(command.strip()) <= 200:
        raise ValueError("請輸入1至200字的控制需求")
    text = "".join(unicodedata.normalize("NFKC", command).split())
    # This prototype intentionally rejects repeating and conditional schedules.
    if re.search(r"每(?:天|週|周|月|隔)|(?:如果|只要|當.*時)|倒數", text):
        raise ValueError("目前僅支援單次、明確時間的預約")
    match = None
    kind = None
    for regex, name in ((REL, "relative"), (DATE_TIME, "date"),
                        (CLOCK, "clock"), (CN_CLOCK, "chinese")):
        found = regex.search(text)
        if found:
            match, kind = found, name
            break
    if match is None:
        if AMBIGUOUS.search(text) or re.search(r"後|到時|明天|後天", text):
            raise ValueError("請指定明確預約時間，例如 1分鐘後、明天08:30")
        return command, None

    prefix = text[:match.start()]
    # Do not silently interpret a compound delay as just its last component.
    if kind == "relative" and re.search(
        rf"(?:{NUM}(?:個)?(?:小時|鐘頭|分鐘|分|天)|{NUM}個)$", prefix
    ):
        raise ValueError("複合時間請換算成單一時間，例如90分鐘後")
    rest = (prefix + text[match.end():]).strip("，,。！!？?")
    rest = re.sub(r"^(?:請|幫我)?(?:預約|預訂|定時|排程)", "", rest)
    if not rest or AMBIGUOUS.search(rest) or re.search(r"後|到時|然後|接著", rest):
        raise ValueError("一次只能預約一個操作及一個時間")
    if re.search(r"開啟|打開|啟動|開風扇|開排風", rest) and re.search(
        r"關閉|關掉|停止|關風扇", rest
    ):
        raise ValueError("一次只能預約一個操作")

    try:
        if kind == "relative":
            if match.group("half"):
                seconds = 1800
            else:
                seconds = _number(match.group("n")) * {
                    "秒": 1, "分": 60, "分鐘": 60,
                    "小時": 3600, "鐘頭": 3600, "天": 86400,
                }[match.group("unit")]
            target = now + timedelta(seconds=seconds)
        else:
            target = _clock_time(match.groupdict(), now, chinese=kind == "chinese")
    except (ValueError, OverflowError):
        raise ValueError("預約時間無效，請使用明確的日期時間") from None
    if not 0 < (target - now).total_seconds() <= MAX_AHEAD_SECONDS:
        raise ValueError("預約時間必須在未來30天內；已過時間請明確指定明天")
    return rest, target.isoformat(timespec="seconds")


def parse_timed_control(command, *, now=None):
    remaining, run_at = extract_schedule(command, now=now)
    operation = parse_control(remaining)
    if run_at is not None:
        operation = {**operation, "run_at": run_at}
    return operation
