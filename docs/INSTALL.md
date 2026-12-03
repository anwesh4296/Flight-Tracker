# Installing Flight Tracker

Flight Tracker watches round-trip airfares for the trips you care about and tells
you when a price drops. It runs on your own computer, keeps your routes private,
and is free. Prices come from Google Flights.

Download the file for your computer from the **Assets** list at the bottom of
this page.

## Windows 10 or 11

1. Download **FlightTracker-…-Windows.zip**.
2. Right-click the downloaded file and choose **Extract All**, then **Extract**.
   (Running the app from inside the zip doesn't work.)
3. Move the extracted **Flight Tracker** folder somewhere permanent, like your
   Documents folder. Keep everything in the folder together.
4. Open the folder and double-click **Flight Tracker.exe**.
5. Windows will probably say **"Windows protected your PC"**. That's because the
   app isn't from a big publisher, not because something is wrong. Click
   **More info**, then **Run anyway**. You only need to do this once.

Tip: right-click **Flight Tracker.exe** and choose **Pin to Start** so it's easy
to find.

## Mac (Apple Silicon: M1 or newer)

1. Download **FlightTracker-…-macOS.zip** and double-click it to unzip it.
2. Drag **Flight Tracker** into your **Applications** folder. (Do this before
   opening it, or starting at login won't work.)
3. Open it from Applications. The Mac will say it can't check the app for
   malicious software, because the app isn't registered with Apple. Click
   **Done**.
4. Open **System Settings → Privacy & Security**, scroll down, and click
   **Open Anyway** next to the message about Flight Tracker. Confirm with your
   password. You only need to do this once.

To check which chip your Mac has: Apple menu → **About This Mac**. If it says
**Intel**, this version won't run on it.

## Using it

- Click **Add a route**. In **From** and **To**, type a city, airport name or
  code (like "orlando", "o'hare" or "MCO"). Pick **All … area** to track every
  airport in a city at once, like all three New York airports.
- Choose the dates you could leave, the days of the week, how many nights, and
  who's traveling. Prices are totals for everyone on the trip.
- Set an **alert price** to get a notification when a fare drops to it.
- The app checks prices slowly in the background so Google doesn't block it. A
  full check of a big route can take a while.
- Closing the window keeps it checking from the tray (Windows) or menu bar
  (Mac). To stop it completely, click that icon and choose **Quit**.

**Alerts on your phone:** install the free **ntfy** app, then open Flight
Tracker's **Settings**, click **Make one up for me** under Phone alerts, and
subscribe to that same topic name in the ntfy app. Click **Send test** to check.

## Updating

When a new version is out, the app's status bar shows **Version … is available**.
Click it, download the new zip, and replace the old app the same way you
installed it. Your routes and price history are kept.

## If something goes wrong

- **"Google is limiting requests"**: the app pauses on its own and tries again
  later. Checking fewer routes, or raising **Seconds between searches** in
  Settings, helps.
- **Every search fails**: Google may have changed its website. Look for a new
  version of the app.
