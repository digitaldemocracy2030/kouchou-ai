import type { ParticipantVotes, Vote } from "./polisImport";
import type { ParticipantPoint } from "./polisProjection";

type Ballots = ParticipantVotes["ballots"];

export const NEIGHBOR_COUNT = 10;
/** 共通回答がこの件数に満たない組を「少ない」とする。統計的な境界ではなく、注意を促すための目安 */
export const FEW_SHARED = 5;
/** 重なった点の座標は、票を足す順番の違いで末尾の桁だけずれる */
const SAME_DISTANCE = 1e-9;

export type SharedAnswers = { shared: number; same: number; opposite: number; pass: number };

/** 2 人がどちらも投票したコメントの数と内訳。パスは回答に数え、未投票は数えない */
export function compareBallots(a: Map<string, Vote>, b: Map<string, Vote>): SharedAnswers {
  const result = { shared: 0, same: 0, opposite: 0, pass: 0 };
  for (const [comment, vote] of a) {
    const other = b.get(comment);
    if (other === undefined) continue;
    result.shared++;
    if (vote === "pass" || other === "pass") result.pass++;
    else if (vote === other) result.same++;
    else result.opposite++;
  }
  return result;
}

const squaredDistance = (a: ParticipantPoint, b: ParticipantPoint) => (a.x - b.x) ** 2 + (a.y - b.y) ** 2;

/** 散布図の上で近い順に最大 10 人。全員分を求めるので、1 人あたり 1 回の走査で済ませる */
export function nearestParticipants(points: ParticipantPoint[], from: ParticipantPoint): ParticipantPoint[] {
  const nearest: ParticipantPoint[] = [];
  const distances: number[] = [];
  for (const point of points) {
    if (point.voter === from.voter) continue;
    const distance = squaredDistance(point, from);
    if (nearest.length === NEIGHBOR_COUNT && distance >= distances[NEIGHBOR_COUNT - 1]) continue;
    let index = nearest.length;
    while (index > 0 && distances[index - 1] > distance) index--;
    nearest.splice(index, 0, point);
    distances.splice(index, 0, distance);
    if (nearest.length > NEIGHBOR_COUNT) {
      nearest.pop();
      distances.pop();
    }
  }
  return nearest;
}

const noVotes = new Map<string, Vote>();

/** 選んだ人に近い人と、それぞれとの共通回答。最後の人と同じ距離で入りきらなかった人数を tied に返す */
export function neighborsWithSharedAnswers(points: ParticipantPoint[], ballots: Ballots, from: ParticipantPoint) {
  const nearest = nearestParticipants(points, from);
  const farthest = nearest.length ? Math.sqrt(squaredDistance(nearest[nearest.length - 1], from)) : 0;
  const within = points.filter(
    (point) => point.voter !== from.voter && Math.sqrt(squaredDistance(point, from)) <= farthest + SAME_DISTANCE,
  );
  const own = ballots.get(from.voter) ?? noVotes;
  return {
    tied: within.length - nearest.length,
    neighbors: nearest.map((point) => ({ point, ...compareBallots(own, ballots.get(point.voter) ?? noVotes) })),
  };
}

/** 全員について近い人との組を調べ、共通回答が無い組・少ない組を数える（同じ 2 人を両側から数えることがある） */
export function summarizeSharedAnswers(points: ParticipantPoint[], ballots: Ballots) {
  const summary = { pairs: 0, none: 0, few: 0 };
  for (const point of points) {
    const own = ballots.get(point.voter) ?? noVotes;
    for (const neighbor of nearestParticipants(points, point)) {
      const { shared } = compareBallots(own, ballots.get(neighbor.voter) ?? noVotes);
      summary.pairs++;
      if (shared === 0) summary.none++;
      if (shared < FEW_SHARED) summary.few++;
    }
  }
  return summary;
}
