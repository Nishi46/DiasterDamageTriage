// "412 KB" under a megabyte, "1.5 MB" above (design: the photo caption, in tabular numbers).
export function formatPhotoSize(bytes: number): string {
  const kb = bytes / 1024
  if (kb < 1024) return `${Math.max(1, Math.round(kb)).toLocaleString('en-US')} KB`
  return `${(kb / 1024).toFixed(1)} MB`
}
