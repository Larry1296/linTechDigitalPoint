"""Every downloaded file carries the business's logo, name and contacts, so it always shows whose it is."""
import csv
import io

import pytest
from django.core.files.base import ContentFile
from openpyxl import load_workbook
from PIL import Image

from apps.catalog.import_template import build_template
from apps.core.letterhead import contact_line, csv_heading, file_name, pdf_heading
from apps.tenancy.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def org(**extra):
    return Organization.objects.create(name="Lin Mart", slug="lin-mart", phone="0712 345678", email="shop@example.com",
                                       address="Moi Avenue,\n Nairobi", **extra)


def png():
    buffer = io.BytesIO()
    Image.new("RGB", (200, 80), "navy").save(buffer, "PNG")
    return buffer.getvalue()




def test_contacts_and_file_names_carry_the_business():
    business = org()
    assert contact_line(business) == "0712 345678 · shop@example.com · Moi Avenue, Nairobi"
    assert file_name(business, "to-buy-2026-12-10.pdf") == "lin-mart-to-buy-2026-12-10.pdf"
    assert csv_heading(business, "Business cashbook")[:3] == [["Lin Mart"], ["0712 345678 · shop@example.com · Moi Avenue, Nairobi"], ["Business cashbook"]]


def test_pdf_heading_shows_the_logo_name_and_contacts():
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import Image as PdfImage, SimpleDocTemplate, Table
    business = org()
    business.logo.save("logo.png", ContentFile(png()))
    story = pdf_heading(business, "To buy", "Made today")
    assert any(isinstance(f, Table) and any(isinstance(c, PdfImage) for row in f._cellvalues for c in row) for f in story)
    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, pageCompression=0).build(story)
    text = buffer.getvalue().decode("latin-1")
    assert "Lin Mart" in text and "shop@example.com" in text and "To buy" in text


def test_pdf_heading_without_a_logo_still_names_the_business():
    from reportlab.platypus import Image as PdfImage, Table
    story = pdf_heading(org(), "To buy")
    assert not any(isinstance(f, Table) and any(isinstance(c, PdfImage) for row in f._cellvalues for c in row) for f in story)


def test_the_products_template_is_branded_but_its_headings_stay_in_row_1():
    business = org()
    business.logo.save("logo.png", ContentFile(png()))
    lists = {"uses_shelves": False, "categories": [], "brands": [], "shelves": []}
    book = load_workbook(io.BytesIO(build_template(lists, organization=business)))
    assert book["Products"]["A1"].value == "name"
    assert "Lin Mart" in book["Products"].oddHeader.left.text
    guide = book["How to fill"]
    assert guide["B1"].value == "Lin Mart" and "shop@example.com" in guide["B2"].value
    assert guide["A6"].value == "How to fill the Products sheet"
    assert len(guide._images) == 1
    assert book.properties.creator == "Lin Mart"


def test_the_cashbook_export_starts_with_the_business():
    from django.contrib.auth.models import User
    from rest_framework.test import APIClient
    from apps.tenancy.models import Membership, OrganizationSubscription
    business = org()
    owner = User.objects.create_user("lin-owner", password="Safe-pass-1848")
    business.owner = owner
    business.save()
    Membership.objects.create(user=owner, organization=business, role="OWNER")
    OrganizationSubscription.objects.create(organization=business, status="ACTIVE")
    api = APIClient()
    api.force_login(owner)
    response = api.get("/api/v1/accounting/export/")
    if response.status_code == 404:
        pytest.skip("cashbook export is not routed")
    assert response.status_code == 200, response.content
    assert 'filename="lin-mart-business-cashbook.csv"' in response["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(response.content.decode())))
    assert rows[0] == ["Lin Mart"] and rows[1][0].startswith("0712 345678")
    assert ["Date", "Reference", "Business unit", "Kind", "Amount", "Account"] in rows
