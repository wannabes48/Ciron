from django.db import transaction
from rest_framework import serializers

from core.api import TenantModelSerializer

from .models import Brand, BranchPrice, Category, CustomerPrice, PriceTier, Product, ProductUnit, Unit
from .pricing import branch_prices as effective_prices


class CategorySerializer(TenantModelSerializer):
    product_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Category
        fields = ["id", "name", "parent", "product_count"]


class BrandSerializer(TenantModelSerializer):
    class Meta:
        model = Brand
        fields = ["id", "name", "manufacturer"]


class UnitSerializer(TenantModelSerializer):
    class Meta:
        model = Unit
        fields = ["id", "name", "abbreviation", "allows_decimal"]


class ProductUnitSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = ProductUnit
        fields = ["id", "name", "factor", "barcode", "retail_price", "wholesale_price"]

    def validate_factor(self, v):
        if v <= 0:
            raise serializers.ValidationError("Must be greater than zero.")
        return v


class PriceTierSerializer(serializers.ModelSerializer):
    unit_name = serializers.CharField(required=False, allow_blank=True, allow_null=True,
                                      help_text="Name of a ProductUnit; blank = base unit")

    class Meta:
        model = PriceTier
        fields = ["id", "unit_name", "min_quantity", "price", "customer_category"]
        read_only_fields = ["id"]

    def to_representation(self, obj):
        data = super().to_representation(obj)
        data["unit_name"] = obj.unit.name if obj.unit_id else None
        return data


class BranchPriceSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True)

    class Meta:
        model = BranchPrice
        fields = ["branch", "branch_name", "retail_price", "wholesale_price", "min_price"]


class ProductSerializer(TenantModelSerializer):
    """Prices in retail_price/wholesale_price/min_price are the product's own (head-office) prices.
    branch_prices lists every branch override; branch_price is the override at the request's branch.
    With context["effective_prices"] (POS endpoints) the three price fields hold the branch's prices."""

    units = ProductUnitSerializer(many=True, required=False)
    price_tiers = PriceTierSerializer(many=True, required=False)
    branch_prices = BranchPriceSerializer(many=True, required=False)
    category_name = serializers.CharField(source="category.name", read_only=True, default=None)
    brand_name = serializers.CharField(source="brand.name", read_only=True, default=None)
    unit_abbr = serializers.CharField(source="unit.abbreviation", read_only=True)
    unit_allows_decimal = serializers.BooleanField(source="unit.allows_decimal", read_only=True)
    stock = serializers.DecimalField(max_digits=14, decimal_places=3, read_only=True, default=None)
    total_stock = serializers.DecimalField(max_digits=14, decimal_places=3, read_only=True, default=None)

    class Meta:
        model = Product
        fields = ["id", "name", "description", "image", "sku", "barcode", "category", "category_name", "brand",
                  "brand_name", "unit", "unit_abbr", "unit_allows_decimal", "parent", "variant_attributes",
                  "cost_price", "retail_price", "wholesale_price", "min_price", "wholesale_min_qty", "tax_type",
                  "reorder_level", "reorder_quantity", "track_stock", "track_batches", "track_serials", "is_active",
                  "units", "price_tiers", "branch_prices", "stock", "total_stock", "created_at", "updated_at"]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {"sku": {"required": False}, "barcode": {"required": False}}

    def validate(self, attrs):
        retail = attrs.get("retail_price", getattr(self.instance, "retail_price", None))
        min_price = attrs.get("min_price", getattr(self.instance, "min_price", None))
        if min_price is not None and retail is not None and min_price > retail:
            raise serializers.ValidationError({"min_price": "Minimum price cannot exceed the retail price."})
        names = [u["name"].strip().lower() for u in attrs.get("units", [])]
        if len(names) != len(set(names)):
            raise serializers.ValidationError({"units": "Unit names must be unique."})
        if "units" not in attrs and self.instance is not None:
            names = [u.name.lower() for u in self.instance.units.all()]
        for tier in attrs.get("price_tiers", []):
            if tier.get("unit_name") and tier["unit_name"].strip().lower() not in names:
                raise serializers.ValidationError({"price_tiers": f"Unknown unit '{tier['unit_name']}'."})
        business = self.context["request"].business
        seen = set()
        for bp in attrs.get("branch_prices", []):
            branch = bp["branch"]
            if branch.business_id != business.pk:
                raise serializers.ValidationError({"branch_prices": "Unknown branch."})
            if branch.pk in seen:
                raise serializers.ValidationError({"branch_prices": f"{branch.name} is listed twice."})
            seen.add(branch.pk)
            b_retail = bp.get("retail_price") if bp.get("retail_price") is not None else retail
            b_min = bp.get("min_price") if bp.get("min_price") is not None else min_price
            if b_min is not None and b_retail is not None and b_min > b_retail:
                raise serializers.ValidationError(
                    {"branch_prices": f"{branch.name}: minimum price cannot exceed the retail price."})
        for field in ("sku", "barcode"):
            value = attrs.get(field)
            if value:
                qs = Product.objects.filter(business=business, **{field: value})
                if self.instance:
                    qs = qs.exclude(pk=self.instance.pk)
                if qs.exists():
                    raise serializers.ValidationError({field: f"Another product already uses this {field}."})
        return attrs

    @transaction.atomic
    def create(self, validated):
        units = validated.pop("units", [])
        tiers = validated.pop("price_tiers", [])
        bprices = validated.pop("branch_prices", [])
        product = Product.objects.create(**validated)
        self._sync(product, units, tiers, bprices)
        return product

    @transaction.atomic
    def update(self, instance, validated):
        units = validated.pop("units", None)
        tiers = validated.pop("price_tiers", None)
        bprices = validated.pop("branch_prices", None)
        instance = super().update(instance, validated)
        self._sync(instance, units, tiers, bprices)
        return instance

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        branch = getattr(request, "branch", None)
        prices = effective_prices(instance, branch)
        data["branch_price"] = None
        if prices.from_branch:
            data["branch_price"] = {"retail_price": str(prices.retail_price),
                                    "wholesale_price": None if prices.wholesale_price is None else str(prices.wholesale_price),
                                    "min_price": None if prices.min_price is None else str(prices.min_price)}
            if self.context.get("effective_prices"):
                data.update(data["branch_price"])
        return data

    def _sync(self, product, units, tiers, bprices=None):
        if units is not None:
            keep = []
            for u in units:
                u = dict(u)
                uid = u.pop("id", None)
                obj = product.units.filter(pk=uid).first() if uid else product.units.filter(name__iexact=u["name"]).first()
                if obj:
                    for k, v in u.items():
                        setattr(obj, k, v)
                    obj.save()
                else:
                    obj = ProductUnit.objects.create(business=product.business, product=product, **u)
                keep.append(obj.pk)
            product.units.exclude(pk__in=keep).delete()
        if tiers is not None:
            product.price_tiers.all().delete()
            by_name = {u.name.lower(): u for u in product.units.all()}
            PriceTier.objects.bulk_create([
                PriceTier(business=product.business, product=product,
                          unit=by_name.get((t.get("unit_name") or "").lower()), min_quantity=t["min_quantity"],
                          price=t["price"], customer_category=t.get("customer_category", ""))
                for t in tiers
            ])
        if bprices is not None:
            product.branch_prices.all().delete()
            BranchPrice.objects.bulk_create([
                BranchPrice(business=product.business, product=product, branch=bp["branch"],
                            retail_price=bp.get("retail_price"), wholesale_price=bp.get("wholesale_price"),
                            min_price=bp.get("min_price"))
                for bp in bprices
                if any(bp.get(k) is not None for k in ("retail_price", "wholesale_price", "min_price"))
            ])


class CustomerPriceSerializer(TenantModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    unit_name = serializers.CharField(source="unit.name", read_only=True, default=None)

    class Meta:
        model = CustomerPrice
        fields = ["id", "customer", "product", "product_name", "unit", "unit_name", "price"]
