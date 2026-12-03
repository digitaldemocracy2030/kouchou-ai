import type { Result } from "@/type";
import { getCommentNum } from "../comment-num";

const withValue = (value: unknown) => ({ comment_num: value }) as Pick<Result, "comment_num">;

describe("getCommentNum", () => {
  it("0 以上の整数はそのまま返す", () => {
    expect(getCommentNum(withValue(1234))).toBe(1234);
    expect(getCommentNum(withValue(0))).toBe(0);
  });

  it("旧形式のレポートのように値が無ければ undefined を返す", () => {
    expect(getCommentNum({} as Pick<Result, "comment_num">)).toBeUndefined();
    expect(getCommentNum(withValue(null))).toBeUndefined();
  });

  it("整数でない値・負の値・安全な整数の範囲外は undefined を返す", () => {
    expect(getCommentNum(withValue("1234"))).toBeUndefined();
    expect(getCommentNum(withValue(12.5))).toBeUndefined();
    expect(getCommentNum(withValue(-1))).toBeUndefined();
    expect(getCommentNum(withValue(Number.MAX_SAFE_INTEGER + 1))).toBeUndefined();
  });
});
