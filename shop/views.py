from .models import Product, Category, Color
from django.core.paginator import Paginator
from django.db.models import ExpressionWrapper, F, IntegerField, Max, Min, Q
from django.shortcuts import get_object_or_404, render



def home(request):
    """صفحه اصلی سایت رستا"""

    categories = Category.objects.filter(
        is_active=True,
        parent=None,
    ).order_by("order")

    best_sellers = Product.objects.filter(
        is_active=True,
        is_best_seller=True,
    ).select_related("category")[:3]

    context = {
        "categories": categories,
        "best_sellers": best_sellers,
    }
    return render(request, "shop/home.html", context)

def about(request):
    return render(request, "shop/about.html")

def product_detail(request, slug):
    """
    صفحه‌ی جزئیات محصول.
    - گالری تصاویر
    - رنگ‌های موجود
    - محصولات مشابه (همون دسته)
    - نظرات
    """
    product = get_object_or_404(
        Product.objects
            .select_related("category")
            .prefetch_related("images", "colors", "reviews__user"),
        slug=slug,
        is_active=True,
    )
    
    similar_products = Product.objects.filter(
        category=product.category,
        is_active=True,
    ).exclude(pk=product.pk)[:4]
    
    reviews = product.reviews.all()
    rating_stats = reviews.aggregate(
        avg=Avg("rating"),
        count=Count("id"),
    )
    
    user_review = None
    if request.user.is_authenticated:
        user_review = reviews.filter(user=request.user).first()
    
    in_wishlist = False
    if request.user.is_authenticated:
        in_wishlist = product.wishlisted_by.filter(user=request.user).exists()
    
    context = {
        "product": product,
        "similar_products": similar_products,
        "reviews": reviews,
        "avg_rating": rating_stats["avg"] or 0,
        "review_count": rating_stats["count"],
        "user_review": user_review,
        "in_wishlist": in_wishlist,
    }
    return render(request, "shop/product_detail.html", context)

PER_PAGE = 12

SORT_OPTIONS = [
    ("best", "پرفروش‌ترین‌ها", ["-is_best_seller", "-created_at"]),
    ("new", "جدیدترین‌ها", ["-created_at"]),
    ("discount", "پرتخفیف‌ها", ["-discount_percent", "-created_at"]),
    ("price_high", "بیشترین قیمت", ["-sale_price"]),
    ("price_low", "کمترین قیمت", ["sale_price"]),
]
SORT_MAP = {key: order for key, _label, order in SORT_OPTIONS}

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

def _normalize(text):
    text = (text or "").translate(_DIGITS)
    return text.replace("ي", "ی").replace("ك", "ک").strip()


def _to_int(value):
    value = _normalize(value).replace(",", "").replace("،", "")
    return int(value) if value.isdigit() else None

def _category_tree_ids(category):
    ids = [category.id]
    frontier = [category.id]
    while frontier:
        frontier = list(
            Category.objects.filter(parent_id__in=frontier, is_active=True).values_list(
                "id", flat=True
            )
        )
        ids.extend(frontier)
    return ids


def product_list(request, slug=None):
    category = None

    # sale_price = قیمت بعد از تخفیف، برای مرتب‌سازی و فیلتر قیمت در دیتابیس
    products = (
        Product.objects.filter(is_active=True, category__is_active=True)
        .select_related("category")
        .annotate(
            sale_price=ExpressionWrapper(
                F("price") * (100 - F("discount_percent")) / 100,
                output_field=IntegerField(),
            )
        )
    )

    #categories
    if slug:
        category = get_object_or_404(Category, slug=slug, is_active=True)
        products = products.filter(category_id__in=_category_tree_ids(category))

    #search
    q = _normalize(request.GET.get("q", ""))
    if q:
        products = products.filter(
            Q(name__icontains=q)
            | Q(short_description__icontains=q)
            | Q(material__icontains=q)
            | Q(category__name__icontains=q)
        )

    bounds = products.aggregate(lowest=Min("sale_price"), highest=Max("sale_price"))
    available_colors = Color.objects.filter(
        products__in=products.values("pk")
    ).distinct()

    #filters
    min_price = _to_int(request.GET.get("min_price"))
    max_price = _to_int(request.GET.get("max_price"))
    if min_price is not None:
        products = products.filter(sale_price__gte=min_price)
    if max_price is not None:
        products = products.filter(sale_price__lte=max_price)

    selected_colors = [c for c in request.GET.getlist("color") if c.isdigit()]
    if selected_colors:
        products = products.filter(colors__id__in=selected_colors).distinct()

    in_stock = request.GET.get("in_stock") == "1"
    if in_stock:
        products = products.filter(stock__gt=0)

    on_sale = request.GET.get("on_sale") == "1"
    if on_sale:
        products = products.filter(discount_percent__gt=0)

    #sorting system
    sort = request.GET.get("sort")
    if sort not in SORT_MAP:
        sort = "best"
    products = products.order_by(*SORT_MAP[sort])

    paginator = Paginator(products, PER_PAGE)
    page_obj = paginator.get_page(request.GET.get("page"))

    #proses of save filter when change sorting method
    params = request.GET.copy()
    params.pop("page", None)
    sort_links = []
    for key, label, _order in SORT_OPTIONS:
        p = params.copy()
        p["sort"] = key
        sort_links.append(
            {"label": label, "url": "?" + p.urlencode(), "active": key == sort}
        )

    has_filters = bool(
        min_price is not None
        or max_price is not None
        or selected_colors
        or in_stock
        or on_sale
    )

    reset_params = {}
    if q:
        reset_params["q"] = q
    if sort != "best":
        reset_params["sort"] = sort
    reset_qs = "&".join(f"{k}={v}" for k, v in reset_params.items())

    #nav categories
    if category:
        nav_categories = category.children.filter(is_active=True)
    else:
        nav_categories = Category.objects.filter(parent__isnull=True, is_active=True)

    context = {
        "category": category,
        "q": q,
        "page_obj": page_obj,
        "total": paginator.count,
        "sort_links": sort_links,
        "query_string": params.urlencode(),
        "available_colors": available_colors,
        "selected_colors": selected_colors,
        "bounds": bounds,
        "min_price": min_price,
        "max_price": max_price,
        "in_stock": in_stock,
        "on_sale": on_sale,
        "sort": sort,
        "has_filters": has_filters,
        "reset_url": "?" + reset_qs if reset_qs else "?",
        "nav_categories": nav_categories,
    }
    return render(request, "shop/product_list.html", context)
