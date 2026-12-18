import type { components } from './types'

export type ScanStatus = components['schemas']['ScanResponse']['status']
export type ScanCounts = components['schemas']['ScanCounts']
export type ScanResponse = components['schemas']['ScanResponse']
export type ScanStartResponse = components['schemas']['ScanStartResponse']
export type ScanStopResponse = components['schemas']['ScanStopResponse']
export type Region = components['schemas']['RegionResponse']
export type FailedExtraction = components['schemas']['FailedExtractionResponse']
export type Movement = components['schemas']['MovementResponse']
export type MovementSummary = components['schemas']['MovementSummaryResponse']
export type MovementSource = components['schemas']['MovementSourceResponse']
export type MovementHistory = components['schemas']['MovementHistoryResponse']
export type ApiErrorBody = components['schemas']['ErrorResponse']
