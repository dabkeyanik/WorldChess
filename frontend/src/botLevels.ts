/** Bot levels, weakest first. Keys match the backend's BOT_LEVELS. */
export const BOT_LEVELS = [
  { key: 'beginner', label: 'Beginner', desc: 'Makes real mistakes' },
  { key: 'easy', label: 'Easy', desc: 'Good for learning' },
  { key: 'casual', label: 'Casual', desc: 'Plays loosely' },
  { key: 'medium', label: 'Medium', desc: 'Balanced challenge' },
  { key: 'tough', label: 'Tough', desc: 'Punishes mistakes' },
  { key: 'hard', label: 'Hard', desc: 'Expert level' },
  { key: 'master', label: 'Master', desc: 'Very strong' },
  { key: 'grandmaster', label: 'Grandmaster', desc: 'Strongest bot' },
] as const;

export type BotLevel = typeof BOT_LEVELS[number]['key'];

export const DEFAULT_BOT_LEVEL: BotLevel = 'medium';

export const botLevelInfo = (key: BotLevel) => BOT_LEVELS.find(level => level.key === key) ?? BOT_LEVELS[3];

export const isBotLevel = (value: unknown): value is BotLevel =>
  BOT_LEVELS.some(level => level.key === value);

/** The lowest Game Review accuracy for "played like" each bot level, strongest first.
 *  Each level played 16 games against itself (random countries, colours swapped),
 *  reviewed at the second pass: its median accuracy, made to rise with the level
 *  (Medium to Hard overlap) and spread by the ladder ratings, gives its centre; each
 *  limit is halfway between two centres. One game is a rough guide: the middle levels
 *  are under a point apart, and a level's own games landed in its band 3% (Medium) to
 *  64% (Beginner) of the time. */
const PLAYED_LIKE: [number, BotLevel][] = [
  [96.1, 'grandmaster'], [95.1, 'master'], [93.8, 'hard'], [93.0, 'tough'],
  [92.2, 'medium'], [91.2, 'casual'], [87.3, 'easy'], [0, 'beginner'],
];

/** The bot level a game's accuracy (0..100) is most like. */
export const playedLike = (accuracy: number) =>
  botLevelInfo(PLAYED_LIKE.find(([least]) => accuracy >= least)![1]);
