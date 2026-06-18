import logging

from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv())


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    print("Paste transcript text below.")
    print("Enter two consecutive blank lines when done. Ctrl+C to quit.\n")

    lines: list[str] = []
    blank_count = 0

    try:
        while True:
            line = input()
            if line == "":
                blank_count += 1
                if blank_count >= 2:
                    break
                lines.append(line)
            else:
                blank_count = 0
                lines.append(line)
    except (EOFError, KeyboardInterrupt):
        pass

    text = "\n".join(lines).strip()
    if not text:
        print("No text provided. Exiting.")
        return

    from agents.agent import process_transcript
    process_transcript(text, source="manual")


if __name__ == "__main__":
    main()
