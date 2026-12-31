COOLDOWNS = {
    "pat": 900,
    "highfive": 900,
    "hug": 900,
    "flower": 900,
    "checkin": 1800,
    "compliment": 1800,
    "comfort": 1800,
    "coffee": 1800,
    "bake": 2700,
    "gift": 3600,
    "letter": 3600,
    "hangout": 3600,
}


def format_wait(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)

    parts = []

    if hours:
        parts.append(f"{hours}h")

    if minutes:
        parts.append(f"{minutes}m")

    if seconds or not parts:
        parts.append(f"{seconds}s")

    return " ".join(parts)
