# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Jawne błędy infrastruktury AI; nie zawierają tekstów prywatnych faktur."""


class AICoreError(RuntimeError):
    code = "internal_error"

    def __init__(self, message: str):
        super().__init__(message)


class ModelUnavailable(AICoreError):
    code = "provider_unavailable"


class VisionRejected(ModelUnavailable):
    """Ollama odrzuciła żądanie z obrazami (np. model tekstowy lub brak RAM/VRAM).

    Osobna klasa pozwala przejść na analizę samego tekstu OCR bez zgadywania
    na podstawie treści odpowiedzi serwera (ta może zawierać dane faktury).
    """

    code = "vision_rejected"


class ModelWithoutVision(VisionRejected):
    """Ollama deklaruje, że model nie obsługuje obrazów — nic nie wysłano."""

    code = "model_without_vision"

    def __init__(self, model_id: str):
        super().__init__(
            f"Model „{model_id}” rozumie tylko tekst i nie odczyta obrazu "
            "faktury. Wybierz model, który obsługuje obrazy."
        )
        self.model_id = model_id


class InvalidResponse(AICoreError):
    code = "invalid_response"


class ExtractionContextExceeded(InvalidResponse):
    code = "extraction_context_exceeded"

    def __init__(self):
        super().__init__(
            "Tekst nie mieści się w kontekście modelu. "
            "Zaznacz krótszy obszar PDF i wybierz „Odczytaj zaznaczenie”, "
            "a następnie ponów analizę."
        )


class TaskCancelled(AICoreError):
    code = "cancelled"


class TaskTimeout(AICoreError):
    code = "timeout"


class ToolGatewayPending(AICoreError):
    code = "permission_denied"
