# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Etap 4: PDF/OCR → ModelRouter/LLMProvider → walidacja → edycja.

Nie czyta prywatnych dokumentów z repozytorium ani nie zapisuje SQLite.
Zachowuje W1–W4, reguły dat, dowody tekstowe i świadomą akceptację GUI.
"""
from __future__ import annotations

import threading
import uuid
from pathlib import Path
from typing import Callable

from ai_core.errors import (
    AICoreError, ExtractionContextExceeded, ModelUnavailable, ModelWithoutVision,
    TaskCancelled, VisionRejected,
)
from ai_core.ollama import OllamaProvider
from ai_core.router import ModelBinding, ModelRouter
from uslugi.analiza_llm import (
    AnalizaModelu, OcenaPola, ocena_json, przygotuj_zapytanie,
)
from uslugi.okres_rozliczeniowy import popraw_okres_modelu
from uslugi.wizja_pdf import MAKS_BOK_OBRAZU_ZMNIEJSZONY, przygotuj_obrazy_faktury


DOMYSLNY_LIMIT_CZASU = 300


def analizuj_przez_ai_core(
    tekst: str, kategorie: list[str], model: str = "gemma3:4b",
    timeout: int = DOMYSLNY_LIMIT_CZASU, *, wzorzec: dict | None = None,
    model_ekstrakcji: str | None = None,
    postep: Callable[[str], None] | None = None,
    przerwij: threading.Event | None = None,
    podlacz_provider: Callable[[OllamaProvider, str], None] | None = None,
    provider: OllamaProvider | None = None,
    sciezka_pdf: str | Path | None = None,
    skladniki: bool = False,
) -> AnalizaModelu:
    """Ekstrakcja przez wymienny interfejs AI Core, bez Tool Gateway.

    Model ekstrakcji jest opcjonalny. Gdy go nie ma, używany jest model
    główny. Wybrany model musi należeć do lokalnego adaptera.
    """
    if not isinstance(tekst, str) or (not tekst.strip() and sciezka_pdf is None):
        raise ValueError("Wybierz PDF lub odczytaj tekst dokumentu")
    if len(tekst) > 30000:
        raise ExtractionContextExceeded()
    if not isinstance(model, str) or not 0 < len(model.strip()) <= 120:
        raise ValueError("Wybierz lokalny model Ollama")
    if model_ekstrakcji is not None and (
        not isinstance(model_ekstrakcji, str)
        or not 0 < len(model_ekstrakcji.strip()) <= 120
    ):
        raise ValueError("Niepoprawny model ekstrakcji")
    if przerwij is not None and przerwij.is_set():
        raise TaskCancelled("Anulowano analizę")

    adapter = provider if provider is not None else OllamaProvider(timeout=timeout)
    primary = ModelBinding(
        "ollama", model.strip(), roles=frozenset({"main", "extractor"})
    )
    specialists = (
        {"extractor": ModelBinding(
            "ollama", model_ekstrakcji.strip(), roles=frozenset({"extractor"})
        )} if model_ekstrakcji else None
    )
    router = ModelRouter({"ollama": adapter}, primary, specialists)
    active_provider, binding = router.select("extractor")
    # Obrazy są źródłem pierwotnym; tekst OCR (gdy jest) trafia do modelu
    # jako materiał pomocniczy i niezależnie weryfikuje dowody.
    tryb = "obraz" if sciezka_pdf is not None else "tekst"
    obrazy = (
        przygotuj_obrazy_faktury(sciezka_pdf, przerwij=przerwij)
        if tryb == "obraz" else []
    )
    awaryjnie = False
    powod = ""
    stan = {"provider": active_provider, "task_id": ""}

    def uruchom(provider, model_id: str, tryb_zapytania: str) -> dict:
        request = przygotuj_zapytanie(
            tekst, list(kategorie), model_id, wzorzec,
            obraz=tryb_zapytania == "obraz",
        )
        if tryb_zapytania == "obraz":
            request["messages"][-1]["images"] = obrazy
        # Każda próba ma własny token anulowania.
        task_id = "extract:" + uuid.uuid4().hex
        stan["provider"], stan["task_id"] = provider, task_id
        if podlacz_provider is not None:
            podlacz_provider(provider, task_id)
        if przerwij is not None and przerwij.is_set():
            provider.cancel(task_id)
            raise TaskCancelled("Anulowano analizę")
        return provider.generate_structured(
            task_id=task_id, model_id=model_id,
            messages=request["messages"], schema=request["format"],
            timeout=timeout,
        )

    def analizuj(provider, model_id: str) -> dict:
        nonlocal tryb, obrazy, awaryjnie, powod
        if tryb == "obraz":
            try:
                return uruchom(provider, model_id, "obraz")
            except ExtractionContextExceeded:
                # Najpierw mniejsze obrazy, dopiero potem sam tekst.
                obrazy = przygotuj_obrazy_faktury(
                    sciezka_pdf, przerwij=przerwij,
                    maks_bok=MAKS_BOK_OBRAZU_ZMNIEJSZONY,
                )
                try:
                    return uruchom(provider, model_id, "obraz")
                except ExtractionContextExceeded:
                    if not tekst.strip():
                        raise
                    powod = "kontekst"
            except VisionRejected as blad:
                bez_wizji = isinstance(blad, ModelWithoutVision)
                if not tekst.strip():
                    if bez_wizji:
                        raise
                    raise VisionRejected(
                        f"{blad} Model tekstowy może przeanalizować fakturę po "
                        "odczycie tekstu: użyj „Odczytaj cały PDF” i ponów analizę."
                    ) from blad
                powod = "brak_wizji" if bez_wizji else "odrzucone"
            if przerwij is not None and przerwij.is_set():
                raise TaskCancelled("Anulowano analizę")
            tryb, awaryjnie = "tekst", True
        return uruchom(provider, model_id, "tekst")

    if postep is not None:
        postep("ollama")
    try:
        try:
            values = analizuj(active_provider, binding.model_id)
        except ModelUnavailable as blad:
            # Jeśli opcjonalny specjalista jest niedostępny (lub odrzucił
            # obrazy), użyj modelu głównego; bez wycieku do chmury.
            fallback = router.fallback_main("extractor")
            if fallback is None:
                raise
            if przerwij is not None and przerwij.is_set():
                raise TaskCancelled("Anulowano analizę") from blad
            active_provider, binding = fallback
            values = analizuj(active_provider, binding.model_id)
        if przerwij is not None and przerwij.is_set():
            raise TaskCancelled("Anulowano analizę")
        if postep is not None:
            postep("validate")
        tryb_wizji = tryb == "obraz"
        # Interpretacja OCR nie może nadpisać odczytu z obrazu.
        values, changed = (
            (values, set()) if tryb_wizji
            else popraw_okres_modelu(values, tekst)
        )
        scores = ocena_json(values, tekst, list(kategorie), obraz=tryb_wizji, z_modelu=True)
        for field in changed:
            previous = scores[field]
            if previous.poprawne:
                scores[field] = OcenaPola(
                    previous.wartosc, previous.dowod, True,
                    "Okres wyliczony z miesiąca rozliczeniowego w PDF — sprawdź",
                )
        if przerwij is not None and przerwij.is_set():
            raise TaskCancelled("Anulowano analizę")
        wynik_skladnikow = None
        if skladniki and tekst.strip():
            # Osobny krok: tabela składników z dokładnego tekstu (bez obrazów).
            from uslugi.analiza_skladnikow import (
                AnalizaSkladnikow, ocen_skladniki, przygotuj_zapytanie_skladnikow,
            )
            from uslugi.rachunki import kwota_na_grosze

            if postep is not None:
                postep("skladniki")
            kwota = scores["kwota_do_zaplaty"]
            kwota_grosze = kwota_na_grosze(kwota.wartosc) if kwota.poprawne else None
            zapytanie = przygotuj_zapytanie_skladnikow(tekst, binding.model_id)
            task_id = "components:" + uuid.uuid4().hex
            stan["provider"], stan["task_id"] = active_provider, task_id
            if podlacz_provider is not None:
                podlacz_provider(active_provider, task_id)
            if przerwij is not None and przerwij.is_set():
                raise TaskCancelled("Anulowano analizę")
            from uslugi.tabela_rozliczenia import odczytaj_tabele_rozliczenia

            # Najpierw dokładna warstwa PDF z twardą kontrolą sumy; model tylko,
            # gdy tabeli nie da się tak potwierdzić (np. skan, nietypowy układ).
            wynik_skladnikow = odczytaj_tabele_rozliczenia(tekst, kwota_do_zaplaty=kwota_grosze)
            try:
                if wynik_skladnikow is None:
                    odpowiedz = active_provider.generate_structured(
                        task_id=task_id, model_id=binding.model_id,
                        messages=zapytanie["messages"], schema=zapytanie["format"],
                        timeout=timeout,
                    )
                    wynik_skladnikow = ocen_skladniki(odpowiedz, tekst,
                                                      kwota_do_zaplaty=kwota_grosze)
            except TaskCancelled:
                raise
            except AICoreError as blad:
                # Pola główne są gotowe — brak składników nie psuje analizy.
                wynik_skladnikow = AnalizaSkladnikow(blad=str(blad))
            if przerwij is not None and przerwij.is_set():
                raise TaskCancelled("Anulowano analizę")
        zrodlo = "obraz" if tryb_wizji else ("tekst_awaryjny" if awaryjnie else "tekst")
        return AnalizaModelu(binding.model_id, scores, zrodlo,
                             powod_awaryjny=powod if awaryjnie else "",
                             skladniki=wynik_skladnikow)
    finally:
        if podlacz_provider is not None:
            podlacz_provider(stan["provider"], "")
