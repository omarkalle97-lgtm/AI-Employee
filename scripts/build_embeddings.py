import asyncio
import os

from dotenv import load_dotenv
from openai import AsyncOpenAI

from app.rag import EMBEDDINGS_PATH, build_embedding_store


async def main() -> None:
    load_dotenv()
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("OPENAI_API_KEY is not configured.")

    store = await build_embedding_store(AsyncOpenAI())
    print(f"Stored {len(store['chunks'])} embeddings in {EMBEDDINGS_PATH}")


if __name__ == "__main__":
    asyncio.run(main())
