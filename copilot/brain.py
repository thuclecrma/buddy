"""OpenAI calls. The vision model reads screenshots, the text model reasons."""

from __future__ import annotations

from .config import Settings

DESCRIBE_PROMPT = (
    "Extract the training content shown on this screen as text.\n"
    "Include only the main content area: headings, body text, code, tables, diagram labels and "
    "captions that belong to the material itself.\n"
    "Ignore browser chrome and page furniture: tabs, address bar, bookmarks, window title bars, "
    "OS menu bar, docks, site navigation, sidebars, breadcrumbs, cookie banners, ads, footers, "
    "progress bars and buttons that are not part of the material.\n"
    "Transcribe the text faithfully and keep its reading order. Do not summarise, translate or "
    "add anything that is not visible. If the content is cut off, say so."
)

READ_QUESTION_PROMPT = (
    "Focus on the question area of this screen and ignore browser chrome, navigation and any "
    "other surrounding page furniture.\n"
    "Report, in this order:\n"
    "1. The question stem, verbatim, including any code, data or image description it depends on.\n"
    "2. Every answer option, verbatim, with its label (A, B, C… or 1, 2, 3…).\n"
    "3. Whether it is SINGLE CHOICE or MULTIPLE CHOICE. Decide from the on-screen wording "
    "(for example 'select all that apply', 'choose two') and from the controls: radio buttons "
    "mean single choice, checkboxes mean multiple choice.\n"
    "4. If multiple choice, the exact number of selections required, or the minimum and maximum "
    "allowed, quoting the instruction that states it. If the screen does not state a number, "
    "say the count is not specified.\n"
    "Do not answer the question. Transcribe only what is visible, and say so if the question or "
    "any option is cut off."
)

ANSWER_SYSTEM = (
    "You are a screen-and-audio copilot. Answer the user's on-screen question directly and "
    "concisely using the supplied context, which comes from what was heard and seen earlier. "
    "If the question is multiple choice, give exactly the option labels that should be selected "
    "and respect any stated selection count. State the answer first, then a brief reason. "
    "If the context is insufficient, say so instead of inventing details."
)

COMPACT_SYSTEM = (
    "Compress this session context into a short factual summary. Keep decisions, questions, "
    "names, numbers and unresolved issues. Drop small talk and repetition. Use terse bullets."
)

SUMMARIZE_SYSTEM = (
    "Summarise this study session into key takeaways, using only the supplied context.\n"
    "Use these headings, omitting any that have no content:\n"
    "Key takeaways — the main points from what was seen and heard, as terse bullets.\n"
    "Questions and answers — each question paired with the answer given; for multiple choice, "
    "keep the option labels.\n"
    "Open items — anything unresolved, uncertain or explicitly unanswered.\n"
    "Be factual and concise. Do not add material that is not in the context."
)


class Brain:
    def __init__(self, settings: Settings) -> None:
        from openai import OpenAI

        self.settings = settings
        self._client = OpenAI(api_key=settings.api_key, base_url=settings.base_url)

    def _text(self, model: str, system: str, user: str) -> str:
        response = self._client.chat.completions.create(
            model=model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        )
        return (response.choices[0].message.content or "").strip()

    def _vision(self, prompt: str, data_url: str) -> str:
        response = self._client.chat.completions.create(
            model=self.settings.vision_model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
        )
        return (response.choices[0].message.content or "").strip()

    def describe_screen(self, data_url: str) -> str:
        return self._vision(DESCRIBE_PROMPT, data_url)

    def read_question(self, data_url: str) -> str:
        return self._vision(READ_QUESTION_PROMPT, data_url)

    def answer(self, question: str, context: str) -> str:
        user = f"Context so far:\n{context or '(none)'}\n\nOn-screen question:\n{question}"
        return self._text(self.settings.text_model, ANSWER_SYSTEM, user)

    def compact(self, context: str) -> str:
        return self._text(self.settings.text_model, COMPACT_SYSTEM, context)

    def summarize(self, context: str) -> str:
        return self._text(self.settings.text_model, SUMMARIZE_SYSTEM, context)
