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
