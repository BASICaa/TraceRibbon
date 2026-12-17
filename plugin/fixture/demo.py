class Cleaner:
    def run(self, text: str) -> str:
        return " ".join(text.split())

class Reporter:
    def run(self, text: str) -> str:
        return text.upper()

def prepare(text: str) -> str:
    return Cleaner().run(text)
