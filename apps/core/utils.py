import datetime as dt

from django.core.paginator import Paginator
from django.utils import timezone


def client_ip(request):
    """Remote address of the request. Proxy headers are deliberately not trusted here."""
    if request is None:
        return None
    return request.META.get("REMOTE_ADDR") or None


def short_user_agent(ua):
    ua = ua or ""
    browser = next(
        (n for k, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Chrome/", "Chrome"),
                        ("Firefox/", "Firefox"), ("Safari/", "Safari")) if k in ua),
        "Browser",
    )
    system = next(
        (n for k, n in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iOS"),
                        ("iPad", "iOS"), ("Mac OS X", "macOS"), ("Linux", "Linux")) if k in ua),
        "unknown OS",
    )
    return f"{browser} on {system}"


def paginate(request, queryset, per_page=25, *, params=None):
    """Return (page_obj, querystring_without_page)."""
    params = (request.GET if params is None else params).copy()
    if getattr(queryset, "ordered", True) is False:
        queryset = queryset.order_by("pk")
    page_obj = Paginator(queryset, per_page).get_page(params.get("page"))
    params.pop("page", None)

    return page_obj, params.urlencode()



def parse_date(value):
    try:
        return dt.date.fromisoformat(value) if value else None
    except ValueError:
        return None


# NOTE: filter date ranges with these helpers instead of the __date lookup. On MySQL,
# __date with a non-UTC TIME_ZONE needs the server's time zone tables to be loaded.
def day_start(day):
    return timezone.make_aware(dt.datetime.combine(day, dt.time.min))


def next_day_start(day):
    return day_start(day + dt.timedelta(days=1))


def parse_lines(post, names):
    """Turn repeated form fields (name[], name[]...) into a list of dicts, skipping blank rows."""
    columns = [post.getlist(n) for n in names]
    count = max((len(c) for c in columns), default=0)
    rows = []
    for i in range(count):
        row = {n: (col[i] if i < len(col) else "").strip() for n, col in zip(names, columns)}
        if any(row.values()):
            rows.append(row)
    return rows


def decimal_or_error(value, label, *, minimum=None, error=ValueError):
    from decimal import Decimal, InvalidOperation

    try:
        number = Decimal(str(value).replace(",", ""))
    except InvalidOperation:
        raise error(f"{label} must be a number.")
    if minimum is not None and number < minimum:
        raise error(f"{label} must be at least {minimum}.")
    return number


def listing_pagination(request, queryset, *, params=None):
    """Bounded page sizes and shared listing template context."""
    options = (10, 25, 50, 100)
    params = request.GET if params is None else params
    raw = params.get("per_page", "10")
    size = int(raw) if raw in tuple(map(str, options)) else 10
    page_obj, querystring = paginate(request, queryset, per_page=size, params=params)
    return {"page_obj": page_obj, "querystring": querystring, "pagination_params": params,
            "per_page": size, "per_page_options": options,
            "page_range": list(page_obj.paginator.get_elided_page_range(page_obj.number))}
