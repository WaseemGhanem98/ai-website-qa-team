"""Create the shop's catalogue once: three products and the SAVE10 voucher.

Run with the shop's own interpreter after `migrate`:
    var/oscar/.venv/bin/python -m benchmark.oscar_site.seed
Uses Oscar's own models and its normal pricing, stock and offer rules.
"""

import os
from datetime import timedelta
from decimal import Decimal

PRODUCTS = (
    ("Enamel Mug", "ENAMEL-MUG", Decimal("12.00")),
    ("Dot-grid Notebook", "DOT-NOTEBOOK", Decimal("5.50")),
    ("Brass Desk Lamp", "BRASS-LAMP", Decimal("34.00")),
)
VOUCHER = "SAVE10"


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "benchmark.oscar_site.settings")
    import django

    django.setup()
    from django.contrib.sites.models import Site
    from django.utils import timezone
    from oscar.core.loading import get_model

    Product = get_model("catalogue", "Product")
    ProductClass = get_model("catalogue", "ProductClass")
    Category = get_model("catalogue", "Category")
    ProductCategory = get_model("catalogue", "ProductCategory")
    Partner = get_model("partner", "Partner")
    StockRecord = get_model("partner", "StockRecord")
    Range = get_model("offer", "Range")
    Benefit = get_model("offer", "Benefit")
    Condition = get_model("offer", "Condition")
    ConditionalOffer = get_model("offer", "ConditionalOffer")
    Voucher = get_model("voucher", "Voucher")

    Site.objects.update_or_create(id=1, defaults={"domain": "127.0.0.1", "name": "Oscar test shop"})
    if Product.objects.exists():
        print("catalogue already seeded")
        return
    goods = ProductClass.objects.create(name="Goods", requires_shipping=True, track_stock=True)
    category = Category.objects.add_root({"name": "Desk"})  # treebeard 7 manager API
    partner = Partner.objects.create(name="QA Partner")
    for title, sku, price in PRODUCTS:
        product = Product.objects.create(
            title=title, product_class=goods, structure="standalone", is_public=True
        )
        ProductCategory.objects.create(product=product, category=category)
        StockRecord.objects.create(
            product=product, partner=partner, partner_sku=sku, price=price, num_in_stock=100
        )

    everything = Range.objects.create(name="Everything", includes_all_products=True)
    benefit = Benefit.objects.create(range=everything, type="Percentage", value=Decimal("10"))
    condition = Condition.objects.create(range=everything, type="Count", value=1)
    offer = ConditionalOffer.objects.create(
        name="10% off with SAVE10",
        offer_type="Voucher",
        condition=condition,
        benefit=benefit,
    )
    now = timezone.now()
    voucher = Voucher.objects.create(
        name="Save ten percent",
        code=VOUCHER,
        usage="Multi-use",
        start_datetime=now - timedelta(days=1),
        end_datetime=now + timedelta(days=3650),
    )
    voucher.offers.add(offer)
    print(f"seeded {len(PRODUCTS)} products and voucher {VOUCHER}")


if __name__ == "__main__":
    main()
