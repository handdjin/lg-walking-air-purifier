import { Image } from 'expo-image';
import { useFocusEffect } from 'expo-router';
import { useCallback, useContext, useRef, useState } from 'react';
import { ScrollView, StyleSheet, View } from 'react-native';

import { FloorPlan } from '@/components/airy/floor-plan';
import { AiryScreen, Button, Card, colors, Copy, Header, layout } from '@/components/airy/ui';
import { AuthStateContext, clearSession } from '@/lib/auth-session';
import { formatTime, roomName, simulationRequest, type HouseMap, type Room, type SimulatorState } from '@/lib/simulation';

const reasons: Record<string, string> = {
  all_predictions_below_threshold: 'All room forecasts are below the threshold.',
  no_reachable_candidate: 'No reachable destination is available.',
  current_room_selected: 'Airy is staying in the current room.',
  highest_score: 'Airy selected this room based on predicted pollution and travel time.',
};

type Connection = 'loading' | 'online' | 'offline';

function ConnectionCard({ loading, reconnect }: { loading: boolean; reconnect: () => void }) {
  return (
    <View style={styles.system}>
      <Card style={styles.systemCard}>
        <View style={styles.systemIcon}>
          <Image source={loading ? require('@/assets/airy/LoadingGlyph.svg') : require('@/assets/airy/ConnectionFailedGlyph.svg')} style={styles.systemGlyph} />
        </View>
        <Copy size={22} bold color={colors.red}>{loading ? 'Loading...' : 'Connection Failed'}</Copy>
        <Copy size={12} color={colors.muted} style={styles.centerText}>
          {loading ? 'Connecting to your air purifier.' : 'Unable to connect to your air purifier.'}
        </Copy>
        <Button style={styles.fullWidth} label={loading ? 'Loading...' : 'Reconnect'} disabled={loading} onPress={reconnect} />
      </Card>
      <Copy size={12} color={colors.muted} style={styles.centerText}>
        {loading ? 'Device status will appear once connected.' : 'Reconnect to load the latest simulation state.'}
      </Copy>
    </View>
  );
}

function DeviceStatus({ state }: { state: SimulatorState }) {
  const status = state.finished ? 'Finished'
    : !state.is_running ? 'Paused'
    : state.device_state === 'stopped' ? 'Stopped'
    : state.device_state === 'docked' ? 'Docked'
    : state.device_state === 'returning' ? 'Returning'
    : state.status === 'moving' ? 'Moving'
    : state.is_measuring ? 'Measuring'
    : state.is_purifying ? 'Purifying' : 'Idle';
  const tint = {
    Finished: colors.muted, Paused: colors.gold, Stopped: colors.gold, Docked: colors.muted,
    Returning: colors.blue, Moving: colors.blue, Measuring: colors.purple, Purifying: colors.green, Idle: colors.muted,
  }[status];
  const dot = status === 'Moving' || status === 'Returning' ? require('@/assets/airy/StatusDotHome.svg')
    : status === 'Paused' || status === 'Stopped' ? require('@/assets/airy/StatusDotManual.svg') : undefined;
  return <Card style={styles.deviceStatus}>
    <View style={layout.row}>
      <Copy size={15} bold>Device Status</Copy>
      <View style={styles.badge}>
        {dot ? <Image source={dot} style={styles.dot} /> : <View style={[styles.dot, { backgroundColor: tint }]} />}
        <Copy size={11} color={tint} bold>{status}</Copy>
      </View>
    </View>
  </Card>;
}

function AirQuality({ room, state }: { room: Room; state: SimulatorState }) {
  const observation = state.observations[room.id];
  const measurement = observation?.pm25;
  const prediction = state.ai_prediction?.status === 'ok' ? state.ai_prediction.predictions[room.id] : null;
  const age = observation?.age_seconds;
  const elapsed = age == null ? 'Age unavailable' : age < 60 ? `${age} sec ago` : `${Math.floor(age / 60)} min ago`;
  const name = roomName(room.id, room.name);
  return <Card style={styles.airCard}>
    <Copy size={12} bold>{name}</Copy>
    <View>
      <Copy size={9} color={colors.muted}>Last PM2.5</Copy>
      <Copy size={18} bold>
        {measurement == null ? '—' : measurement.toFixed(1)}
        {measurement != null && <Copy size={8} color={colors.muted}>{'\u00a0µg/m³'}</Copy>}
      </Copy>
    </View>
    <View>
      <Copy size={9} color={colors.muted}>30-min AI Forecast</Copy>
      <Copy size={18} color={colors.red} bold>
        {prediction == null ? '—' : prediction.toFixed(1)}
        {prediction != null && <Copy size={8} color={colors.muted}>{'\u00a0µg/m³'}</Copy>}
      </Copy>
    </View>
    <Copy size={9} color={colors.muted}>
      {measurement == null ? 'Not Measured\nInitial Measurement Required' : `Measured\n${elapsed}`}
    </Copy>
  </Card>;
}

type Command = (endpoint: string, body?: object) => void;

function Operations({ map, state, busy, command }: { map: HouseMap; state: SimulatorState; busy: boolean; command: Command }) {
  const manual = state.mode === 'manual';
  const pending = state.mode !== state.active_mode;
  const supportsDeviceControls = state.device_state != null;
  const device = state.device_state ?? 'running';
  const operating = device === 'running' || device === 'returning';
  return <>
    <Card style={styles.modeCard}>
      <Copy size={12} bold>Operation Mode</Copy>
      <View style={styles.modeSelector}>
        {(['auto', 'manual'] as const).map(mode => (
          <Button key={mode} compact label={mode === 'auto' ? 'Auto' : 'Manual'}
            selected={state.mode === mode} variant={state.mode === mode ? 'primary' : 'secondary'}
            disabled={busy || state.finished} style={styles.modeButton} onPress={() => {
              if (state.mode !== mode) command('mode', { mode });
            }} />
        ))}
      </View>
      {pending && <Copy size={11} color={colors.gold}>Mode switches after Airy reaches its current destination.</Copy>}
    </Card>
    <View style={styles.controls}>
      <Button compact label="Start" disabled={!supportsDeviceControls || busy || state.finished || operating}
        style={styles.deviceButton} onPress={() => command('device/start')} />
      <Button compact label="Stop" disabled={!supportsDeviceControls || busy || state.finished || !operating}
        style={styles.deviceButton} onPress={() => command('device/stop')} />
      <Button compact label="Return" accessibilityLabel="Return to Dock" variant="secondary"
        disabled={!supportsDeviceControls || busy || state.finished || device === 'docked' || device === 'returning'}
        style={styles.deviceButton} onPress={() => command('device/dock')} />
    </View>
    {!supportsDeviceControls && (
      <Copy size={11} color={colors.muted}>Device controls require a server update.</Copy>
    )}
    {manual && <Card style={styles.modeCard}>
      <Copy bold>Destination Selection</Copy>
      <View style={layout.columns}>
        {map.rooms.map(room => <Button key={room.id} compact label={roomName(room.id, room.name)}
          selected={state.destination === room.id} variant={state.destination === room.id ? 'primary' : 'secondary'}
          disabled={busy || state.finished || pending || !operating}
          onPress={() => command('move', { target_room: room.id })} />)}
      </View>
      {!operating && <Copy size={11} color={colors.muted}>Start Airy to choose a destination.</Copy>}
    </Card>}
  </>;
}

export default function HomeScreen() {
  const setSignedIn = useContext(AuthStateContext);
  const signOutInProgress = useRef(false);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState(false);
  const [map, setMap] = useState<HouseMap>();
  const [state, setState] = useState<SimulatorState>();
  const [connection, setConnection] = useState<Connection>('loading');
  const [commandError, setCommandError] = useState('');
  const [demoError, setDemoError] = useState('');
  const [demoOpen, setDemoOpen] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const [busy, setBusy] = useState(false);
  const polling = useRef<Promise<void> | null>(null);
  const commanding = useRef(false);
  const loadedMap = useRef<HouseMap | undefined>(undefined);

  const refresh = useCallback((reconnect = false) => {
    if (polling.current) return polling.current;
    if (reconnect) setConnection('loading');

    const request = Promise.all([
      simulationRequest<SimulatorState>('status'),
      reconnect || !loadedMap.current ? simulationRequest<HouseMap>('map') : loadedMap.current,
    ]).then(([nextState, nextMap]) => {
      loadedMap.current = nextMap;
      setMap(nextMap);
      setState(nextState);
      setConnection('online');
    }).catch(() => {
      setConnection('offline');
    }).finally(() => {
      polling.current = null;
    });

    polling.current = request;
    return request;
  }, []);

  useFocusEffect(useCallback(() => {
    const poll = () => {
      if (!commanding.current) void refresh();
    };
    poll();
    const timer = setInterval(poll, 1000);
    return () => clearInterval(timer);
  }, [refresh]));

  const command = async (endpoint: string, body?: object) => {
    if (commanding.current) return;
    commanding.current = true;
    setBusy(true);
    const setError = endpoint === 'reset' || endpoint === 'start' || endpoint.startsWith('demo/') ? setDemoError : setCommandError;
    setError('');
    try {
      await polling.current;
      await simulationRequest(endpoint, {
        method: 'POST',
        ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
      });
    } catch {
      setError('The command could not be completed. Try again.');
    } finally {
      await refresh();
      commanding.current = false;
      setBusy(false);
    }
  };

  const reconnect = async () => {
    setConnection('loading');
    await polling.current;
    await refresh(true);
  };

  const handleSignOut = async () => {
    if (signOutInProgress.current) return;
    signOutInProgress.current = true;
    setSigningOut(true);
    setSignOutError(false);
    try {
      await clearSession();
      setSignedIn(false);
    } catch {
      setSignOutError(true);
    } finally {
      signOutInProgress.current = false;
      setSigningOut(false);
    }
  };

  const advancingToDemoTime = state?.advancing_to_demo_time === true;
  const manual = state?.mode === 'manual';
  const decision = state?.ai_decision;
  return (
    <AiryScreen>
      <Header title="My Airy" subtitle="AI Walking Air Purifier" section="Home" />
      <ScrollView contentContainerStyle={[layout.list, styles.homeList]}>
        {connection !== 'online' || !map || !state ? (
          <ConnectionCard loading={connection === 'loading'} reconnect={reconnect} />
        ) : <>
          <DeviceStatus state={state} />
          <FloorPlan map={map} state={state} />
          {commandError !== '' && <Copy color={colors.red}>{commandError}</Copy>}
          <Operations map={map} state={state} busy={busy || advancingToDemoTime} command={command} />
          <View style={layout.row}>
            <Copy size={16} bold>Room Air Quality</Copy>
            <Copy size={10} color={colors.muted}>µg/m³</Copy>
          </View>
          <View style={styles.controls}>
            {map.rooms.map(room => <AirQuality key={room.id} room={room} state={state} />)}
          </View>
          <Card style={styles.decision}>
            <Copy size={16} bold>AI Decision</Copy>
            <Copy size={10} color={colors.muted}>Selected Destination</Copy>
            <Copy size={20} bold color={colors.red}>{roomName(manual ? state.destination : decision?.target_room, '—')}</Copy>
            <Copy size={10} color={colors.muted}>Decision Reason</Copy>
            <Copy size={12}>{(state.device_state ?? 'running') !== 'running' ? 'AI decisions resume when Airy is running.'
              : manual ? 'Manual Mode is active. Choose a destination in Operation Mode.'
              : decision ? reasons[decision.reason] ?? decision.reason.replaceAll('_', ' ')
              : 'Waiting for measurements and an AI decision.'}</Copy>
          </Card>
        </>}
        {connection === 'online' && state?.can_control_demo && (
          <Card>
            <Button label={demoOpen ? 'Close Demo Controls' : 'Demo Controls'} variant="secondary"
              disabled={busy} onPress={() => {
                setConfirmReset(false);
                setDemoError('');
                setDemoOpen(!demoOpen);
              }} />
            {demoOpen && <>
              <Copy>Simulation clock: {formatTime(state.simulation_time_seconds)} · {advancingToDemoTime ? 'Advancing to 11:30' : state.is_running ? 'Running' : 'Paused'}</Copy>
              {confirmReset ? <>
                <Copy bold>Reset the shared simulation for everyone?</Copy>
                <Copy size={11} color={colors.muted}>The clock will return to 00:00:00 and pause.</Copy>
                <View style={styles.controls}>
                  <Button compact label="Cancel" variant="secondary" disabled={busy} onPress={() => setConfirmReset(false)} />
                  <Button compact label="Confirm Reset" disabled={busy || advancingToDemoTime} onPress={() => {
                    setConfirmReset(false);
                    void command('reset');
                  }} />
                </View>
              </> : <Button label="Reset Demo" variant="secondary" disabled={busy || advancingToDemoTime}
                onPress={() => setConfirmReset(true)} />}
              <Button label={advancingToDemoTime ? 'Advancing to 11:30...' : 'Advance to 11:30'}
                variant="secondary" disabled={busy || confirmReset || advancingToDemoTime || state.simulation_time_seconds >= 41400}
                onPress={() => command('demo/advance-to-1130')} />
              <Button label="Start Simulation" disabled={busy || state.is_running || confirmReset || advancingToDemoTime}
                onPress={() => command('start')} />
              {state.demo_time_error && <Copy color={colors.red}>Could not reach 11:30. Reset the demo before trying again.</Copy>}
              {demoError !== '' && <Copy color={colors.red}>{demoError}</Copy>}
            </>}
          </Card>
        )}
        {signOutError && <Copy color={colors.red}>Unable to sign out. Try again.</Copy>}
        <Button label={signingOut ? 'Signing Out...' : 'Sign Out'} variant="secondary"
          disabled={signingOut} onPress={handleSignOut} />
      </ScrollView>
    </AiryScreen>
  );
}

const styles = StyleSheet.create({
  system: { marginTop: 104, gap: 24 },
  systemCard: { paddingHorizontal: 24, paddingVertical: 30, gap: 15, alignItems: 'center' },
  systemIcon: { width: 64, height: 64, borderRadius: 32, alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(255,255,255,0.55)' },
  systemGlyph: { width: 30, height: 30 },
  fullWidth: { alignSelf: 'stretch' },
  centerText: { textAlign: 'center' },
  badge: { flexDirection: 'row', alignItems: 'center', gap: 7, paddingHorizontal: 11, paddingVertical: 6, borderRadius: 20, backgroundColor: colors.white },
  dot: { width: 6, height: 6, borderRadius: 3 },
  homeList: { gap: 10 },
  deviceStatus: { paddingVertical: 7 },
  controls: { flexDirection: 'row', gap: 8 },
  modeCard: { paddingHorizontal: 12, paddingVertical: 12, gap: 8 },
  modeSelector: { flexDirection: 'row', gap: 6 },
  modeButton: { minHeight: 40 },
  deviceButton: { minHeight: 44 },
  airCard: { flex: 1, minWidth: 0, paddingHorizontal: 10, paddingVertical: 10, borderRadius: 22, gap: 6 },
  decision: { gap: 7 },
});
