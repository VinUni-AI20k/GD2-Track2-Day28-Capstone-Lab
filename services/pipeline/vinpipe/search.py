import argparse
import json

from vinpipe.docs import search


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("query")
    parser.add_argument("--role", default="viewer")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--category")
    args = parser.parse_args()
    print(json.dumps(search(args.query, args.role, args.top_k, args.category), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
