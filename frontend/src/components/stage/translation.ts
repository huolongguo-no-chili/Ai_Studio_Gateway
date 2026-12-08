export function translationJsonText(lines: string[], format: unknown): string | null {
  if (!lines.length) return null
  const explicit = format === 'json'
  if (!explicit && !lines.every((line) => line.trimStart().startsWith('{') || line.trimStart().startsWith('['))) return null
  try {
    if (lines.length === 1) {
      const raw = lines[0].trim()
      const value = JSON.parse(raw)
      return value !== null && typeof value === 'object' ? JSON.stringify(value, null, 2) : raw
    }
    return JSON.stringify(lines.map((line) => JSON.parse(line)), null, 2)
  } catch {
    return explicit ? lines.join('\n') : null
  }
}
