import { describe, expect, it } from 'vitest'

import { filterZones, modernZone, zoneLabel, zoneList, zoneOffset } from './timezone'

describe('time zone helpers', () => {
  const zones = ['America/New_York', 'Asia/Kolkata', 'Europe/London', 'America/Argentina/Buenos_Aires']

  it('finds a zone by any part of its name, ignoring case and underscores', () => {
    expect(filterZones(zones, 'kolkata')).toEqual(['Asia/Kolkata'])
    expect(filterZones(zones, 'new york')).toEqual(['America/New_York'])
    expect(filterZones(zones, 'buenos aires')).toEqual(['America/Argentina/Buenos_Aires'])
    expect(filterZones(zones, 'america york')).toEqual(['America/New_York'])
    expect(filterZones(zones, '  ')).toEqual(zones)
    expect(filterZones(zones, 'mars')).toEqual([])
  })

  it('labels zones for people', () => {
    expect(zoneLabel('America/New_York')).toBe('America / New York')
  })

  it('always lists the saved zone and UTC', () => {
    const list = zoneList('Etc/Unlisted')
    expect(list[0]).toBe('Etc/Unlisted')
    expect(list).toContain('UTC')
    expect(zoneList()).toContain('Asia/Kolkata')
    expect(zoneList()).not.toContain('Asia/Calcutta')
  })

  it('names zones the way the time zone database does today', () => {
    expect(modernZone('Asia/Calcutta')).toBe('Asia/Kolkata')
    expect(modernZone('Europe/London')).toBe('Europe/London')
  })

  it('shows the offset in force at a given moment', () => {
    expect(zoneOffset('Asia/Kolkata', new Date('2026-12-20T00:00:00Z'))).toBe('GMT+5:30')
    expect(zoneOffset('Europe/London', new Date('2026-07-01T00:00:00Z'))).toBe('GMT+1')
    expect(zoneOffset('Not/AZone')).toBe('')
  })
})
