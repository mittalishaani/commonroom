from io import BytesIO

from django import forms
from PIL import Image, ImageOps

from .models import ListingReport, PickupPoint, Resource


class PhotoField(forms.FileField):
    widget = forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"})

    def clean(self, data, initial=None):
        upload = super().clean(data, initial)
        if upload is None:
            return None
        if upload.size > 8 * 1024 * 1024:
            raise forms.ValidationError("Upload a photo of 8 MB or less.")
        try:
            with Image.open(upload, formats=["JPEG", "PNG", "WEBP"]) as source:
                if source.width * source.height > 25_000_000:
                    raise forms.ValidationError("The photo exceeds 25 megapixels.")
                photo = ImageOps.exif_transpose(source).convert("RGB")
                photo.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
                result = BytesIO()
                photo.save(result, format="JPEG", quality=85)
                return result.getvalue()
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            raise forms.ValidationError("Choose a valid JPEG, PNG, or WebP photo.") from error


class ResourceForm(forms.ModelForm):
    listing_photo = PhotoField(
        required=False, label="Listing photo",
        help_text="Optional. JPEG, PNG or WebP, up to 8 MB. Visible in the catalog when listed.",
    )
    remove_photo = forms.BooleanField(required=False, label="Remove the current listing photo")

    class Meta:
        model = Resource
        fields = [
            "title", "kind", "description", "listing_photo", "remove_photo", "location", "quantity", "max_days",
            "care_instructions", "return_instructions", "fair_use_terms", "pickup_points", "handoff_instructions", "listed",
        ]
        widgets = {
            name: forms.Textarea(attrs={"rows": 3}) for name in (
                "description", "care_instructions", "return_instructions", "fair_use_terms", "handoff_instructions"
            )
        }
        widgets["pickup_points"] = forms.CheckboxSelectMultiple

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not getattr(self.instance, "has_listing_photo", False):
            del self.fields["remove_photo"]
        self.fields["quantity"].max_value = 10000
        self.fields["max_days"].max_value = 365
        self.fields["max_days"].min_value = 1
        self.fields["max_days"].required = False
        self.fields["pickup_points"].queryset = PickupPoint.objects.filter(active=True)
        if self.instance.pk:
            self.fields["kind"].disabled = True
            if self.instance.moderation_hidden:
                self.fields["listed"].disabled = True
                self.fields["listed"].help_text = "This listing can be restored by a moderator."
        else:
            self.initial.setdefault("kind", Resource.Kind.REUSABLE)

    def clean(self):
        data = super().clean()
        if data.get("listing_photo") and data.get("remove_photo"):
            self.add_error("remove_photo", "Choose either a replacement photo or removal.")
        kind = data.get("kind")
        required = {
            Resource.Kind.REUSABLE: ("care_instructions", "return_instructions", "max_days"),
            Resource.Kind.SUBSCRIPTION: ("fair_use_terms", "max_days"),
            Resource.Kind.EXHAUSTIBLE: (),
        }.get(kind, ())
        for field in required:
            if field not in self.errors and not data.get(field):
                self.add_error(field, "This field is required for this resource type.")
        if kind == Resource.Kind.SUBSCRIPTION:
            data["pickup_points"] = PickupPoint.objects.none()
        elif kind and data.get("listed") and "pickup_points" not in self.errors and not data.get("pickup_points"):
            self.add_error("pickup_points", "Choose at least one public point to list a physical item.")
        for field in ("care_instructions", "return_instructions", "fair_use_terms"):
            if field not in required:
                data[field] = ""
        if kind == Resource.Kind.EXHAUSTIBLE:
            data["max_days"] = 1
        quantity = data.get("quantity")
        if quantity is not None:
            if quantity > 10000:
                self.add_error("quantity", "Enter at most 10,000 units or slots.")
            elif self.instance.pk and quantity < self.instance.reserved:
                self.add_error("quantity", f"At least {self.instance.reserved} units or slots are reserved.")
            elif not self.instance.pk and quantity < 1:
                self.add_error("quantity", "Start with at least one unit or slot.")
        return data


class ListingReportForm(forms.ModelForm):
    class Meta:
        model = ListingReport
        fields = ["target", "details"]
        labels = {"target": "What are you reporting?", "details": "What happened?"}
        widgets = {"details": forms.Textarea(attrs={"rows": 3})}


class PickupPointForm(forms.ModelForm):
    class Meta:
        model = PickupPoint
        fields = ["name", "location", "active"]
        help_texts = {"active": "Retire a point by clearing Active. It will stay in existing agreements."}


class ExchangeForm(forms.Form):
    quantity = forms.IntegerField(min_value=1, initial=1)
    days = forms.IntegerField(label="Days needed", min_value=1)
    note = forms.CharField(
        label="Message to the owner", required=False, max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Add any details that help the owner coordinate."}),
    )
    accept_terms = forms.BooleanField(label="I agree to the fair-use terms above")
    terms_signature = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, resource, signature, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["quantity"] = forms.IntegerField(min_value=1, max_value=resource.available, initial=1)
        if resource.kind == Resource.Kind.EXHAUSTIBLE:
            del self.fields["days"]
        else:
            self.fields["days"] = forms.IntegerField(
                label="Days needed", min_value=1, max_value=resource.max_days,
                initial=min(7, resource.max_days),
            )
        if resource.kind != Resource.Kind.SUBSCRIPTION:
            del self.fields["accept_terms"]
            del self.fields["terms_signature"]
            points = resource.pickup_points.filter(active=True)
            self.fields["pickup_point"] = forms.ModelChoiceField(points, label="Agreed pickup point")
            if resource.kind == Resource.Kind.REUSABLE:
                self.fields["return_point"] = forms.ModelChoiceField(points, label="Agreed return point")
        else:
            self.initial["terms_signature"] = signature
            self.signature = signature

    def clean_terms_signature(self):
        if self.cleaned_data["terms_signature"] != self.signature:
            raise forms.ValidationError("The terms changed. Review the updated terms and submit again.")
        return self.signature


class PhotoForm(forms.Form):
    photo = PhotoField()


class RatingForm(forms.Form):
    score = forms.TypedChoiceField(
        label="Peer rating", choices=[("", "Choose a score"), *((n, f"{n} / 5") for n in range(5, 0, -1))],
        coerce=int,
    )
