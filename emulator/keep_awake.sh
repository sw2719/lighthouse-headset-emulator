#!/system/bin/sh
# Keeps the headset awake for the app $1 while nobody wears it. quest.py starts it detached as the adb shell user, so it
# survives losing the connection but not a restart of the Quest. It ends when its pid file is removed.
# Derived from TouchFrame's quest-watchdog.sh, MIT licensed, see third_party/touchframe/LICENSE.
PKG=$1
DIR=/data/local/tmp/lighthouse-emulator
LOG=$DIR/keep_awake.log
echo $$ > $DIR/keep_awake.pid
say() { echo "$(date +%s) $*" >> $LOG; }
say "started"
n=0
alive=1
while [ "$(cat $DIR/keep_awake.pid 2>/dev/null)" = "$$" ]; do
  case "$(dumpsys power 2>/dev/null | grep -m1 mWakefulness=)" in
    *Awake*) ;;
    *) input keyevent KEYCODE_WAKEUP; say "asleep: woke it" ;;
  esac
  if ! dumpsys vrpowermanager 2>/dev/null | grep -m1 -q "Virtual proximity state: CLOSE"; then
    am broadcast -a com.oculus.vrpowermanager.prox_close > /dev/null
    say "proximity was not CLOSE: sent prox_close"
  fi
  if pidof $PKG > /dev/null; then alive=1
  elif [ $alive = 1 ]; then alive=0; say "app is not running"; fi
  if [ $((n % 6)) = 0 ]; then
    say "battery $(dumpsys battery | grep -E '^ *(level|temperature|status):' | tr -d ' ' | tr '\n' ' ')"
  fi
  n=$((n + 1))
  sleep 10
done
say "stopped"
