# How it works

## In one minute

A phone uses separate Bluetooth connections for calls (HFP) and for music (A2DP). Either side may open the music
connection.

On this unit it matters who does it:

- **The car opens it:** music plays.
- **The iPhone opens it:** both sides say "connected", but the unit's Bluetooth module never reports that audio has
  started. Silence, even while the iPhone shows the song as playing.

So every connection is a race. Switching Bluetooth off and on starts a new race, which is why it "helps" after a few tries.

## What the logs show

Who opened the connection decided whether music played. In the logs of the original program, the iPhone was first in 5 of 7
connections, and none of those 5 played. The 2 that the car opened both played. With the patch, every logged connection
that the car opened played too.

The car learns early that the phone supports music: the phone's service list arrives about 4 seconds after calls are
connected. The original program asks for music only 3.7 to 4.0 seconds after that, and in one session it did not ask at
all. The iPhone opened the connection itself 2.3 to 7.6 seconds after the service list, so it often won.

The request comes from another program (most likely the media player), from built-in logic that I could not read. I found
no setting for it.

## What the patch does

The program `PhoneApplication.exe` is told when the phone's service list has arrived. It stores this and tells the media
player, but does not ask for the music connection itself. The patch adds one step at the end: *if the phone supports
music, ask for the music connection now.*

It does not invent a new way to connect. It triggers exactly the same internal step that the unit would otherwise
trigger later. That step still does all its own checks: is a phone there, are calls connected, is music already connected. When
the unit's own request arrives later, it sees that music is connected or on its way.

With the patch, the car asked 0.6 to 0.8 seconds after the service list.

## What it cannot do

- If the iPhone opens the connection *before* the service list arrives, the patch is too late. I saw this once, in
  an early log.
- The real fault is in how the Bluetooth module handles a connection opened by the phone. I know of no newer module
  firmware, and this patch does not touch it.

## What does not help

- **Settings:** I checked the timeouts and retry counts in the unit's configuration files. None controls this wait.
- **The unit's own automatic reconnect:** it works in a 30-second cycle, too slow for this race.
- **The device type the phone reports** ("Class of Device"): the unit does not use it to decide about music.

## The helper program (experimental)

`experimental/a2dpguard` takes the other approach: wait until a silent connection has happened, then disconnect music and
let the car open it again. That would cover the case above. It has not yet had to step in on a real unit, so
whether it works there is unknown.

Addresses, machine code and evidence: [reverse-engineering.md](reverse-engineering.md).
