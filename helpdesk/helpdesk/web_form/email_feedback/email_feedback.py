from frappe import _
from markupsafe import escape


INTRODUCTION = "Let us know if we solved your issue well. It’ll help us serve you better next time."
INTRODUCTION_HTML = '<div class="ql-editor read-mode"><p>{}</p></div>'


def get_context(context):
    if context.get("introduction_text") == INTRODUCTION_HTML.format(INTRODUCTION):
        context.introduction_text = INTRODUCTION_HTML.format(escape(_(INTRODUCTION)))
