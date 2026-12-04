import { describe, expect, it } from "vitest";
import { selectedHighlight, updateTextHighlight } from "../src/cloud/journalHighlights";

describe("text highlight ranges", () => {
  it("uses JavaScript UTF-16 offsets for a selected overlapping occurrence", () => {
    expect(selectedHighlight("😀 banana", 6, 9)).toEqual({ highlight: "ana", highlightStart: 6, highlightEnd: 9 });
  });

  it("preserves a selection after suffix edits and clears it when edits could shift a repeated match", () => {
    const unique = { highlight: "two", highlightStart: 4, highlightEnd: 7 };
    expect(updateTextHighlight("one two end", "one two end!", unique)).toEqual(unique);

    const repeated = { highlight: "echo", highlightStart: 5, highlightEnd: 9 };
    expect(updateTextHighlight("echo echo", "echo echo echo", repeated)).toEqual({
      highlight: undefined, highlightStart: undefined, highlightEnd: undefined,
    });
  });
});
