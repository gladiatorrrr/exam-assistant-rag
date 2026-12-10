"""List the Groq models this API key can use (also proves the key works)."""
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

client = Groq()

models = client.models.list()
for model in sorted(models.data, key=lambda m: m.id):
    print(model.id)
