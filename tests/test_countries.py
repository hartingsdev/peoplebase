"""The country of an address is chosen from a list, in the language of the interface."""

import re

from helpers import read_form, vcard


def offered(page: str) -> list[str]:
    listed = re.search(r'<datalist id="countries">(.*?)</datalist>', page, re.DOTALL)[1]
    return re.findall(r'<option value="([^"]*)">', listed)


def add(service, name, *countries):
    addresses = [{"city": "Town", "country": country} for country in countries]
    return service.create({"first_name": name, "addresses": addresses}, "Browser")


def test_the_country_field_offers_all_countries_by_name(me):
    page = me.get("/new").text
    names = offered(page)
    assert {"Austria", "Germany", "Japan", "Switzerland"} <= set(names) and len(names) > 240
    assert names.index("Austria") < names.index("Germany") < names.index("Japan")
    assert re.search(r'<input name="address_country"[^>]*list="countries"', page)


def test_the_countries_used_most_come_first(service):
    add(service, "Anna", "Austria")
    add(service, "Ben", "Austria")
    add(service, "Cleo", "Japan", "Somewhere else")
    assert service.country_suggestions()[:3] == ["Austria", "Japan", "Afghanistan"]
    assert "Somewhere else" not in service.country_suggestions()


def test_the_own_country_comes_before_the_most_used_one(service):
    add(service, "Anna", "Austria")
    add(service, "Ben", "Austria")
    service.set_me(add(service, "Me", "Japan"))
    assert service.country_suggestions()[:2] == ["Japan", "Austria"]


def test_a_value_that_is_not_in_the_list_stays(me, pc):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "ADR:;;Street 1;Town;;1000;DE"), new=True)
    etag = pc.etag("a1.vcf")
    page = me.get("/contacts/a1/edit").text
    assert re.search(r'<input name="address_country"[^>]*value="DE"', page)
    assert me.post("/contacts/a1/edit", data=read_form(page)).status_code == 200
    assert pc.etag("a1.vcf") == etag
