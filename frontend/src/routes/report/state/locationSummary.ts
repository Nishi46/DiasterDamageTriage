import type { ReportReceipt } from '../../../api/reports'
import type { ChosenLocation } from './location'

// The confirmation card's location line (design screen 5). The receipt says what the server stored; `chosen` only
// supplies the accuracy the phone sent.
export function locationSummary(receipt: ReportReceipt, chosen: ChosenLocation, hasText: boolean): string {
  switch (receipt.locationSource) {
    case 'gps':
      return chosen.kind === 'gps' ? `Your location ±${Math.round(chosen.accuracyM).toLocaleString('en-US')} m` : 'Your location'
    case 'manual':
      return 'Pin you placed'
    case 'exif':
      return 'From your photo'
    default:
      return hasText ? 'No location: from your description' : 'No location'
  }
}
