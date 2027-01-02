from abc import ABC, abstractmethod
from typing import Optional


class BaseAIProvider(ABC):
    """İleriki aşamalarda yerel (Ollama) veya bulut (Gemini/Claude) AI entegrasyonu için soyut arayüz."""

    @abstractmethod
    def summarize(self, text: str, language: str = "tr") -> str:
        raise NotImplementedError

    @abstractmethod
    def rewrite_text(self, text: str, instruction: str) -> str:
        raise NotImplementedError

    @abstractmethod
    def translate(self, text: str, target_lang: str = "tr") -> str:
        raise NotImplementedError

    @abstractmethod
    def analyze_table(self, raw_table_text: str) -> Optional[str]:
        raise NotImplementedError
