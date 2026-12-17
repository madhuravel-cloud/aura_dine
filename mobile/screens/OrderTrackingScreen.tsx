import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Alert,
  Animated,
  Easing,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Ionicons } from "@expo/vector-icons";
import { BlurView } from "expo-blur";
import { LinearGradient } from "expo-linear-gradient";
import {
  AudioModule,
  RecordingPresets,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
} from "expo-audio";
import * as Speech from "expo-speech";
import { API_BASE_URL } from "../constants/config";

export interface OrderItem {
  name: string;
  quantity: number;
  price: number;
}

export interface ActiveOrder {
  order_id: string;
  restaurant_name: string;
  status: string;
  raw_status?: string;
  eta: string;
  rider_name?: string;
  progress_step: number;
  total_amount: number;
  items: OrderItem[];
  delivery_address: string;
}

interface OrderTrackingScreenProps {
  userId: string;
  initialOrder: ActiveOrder;
  onBackToHome: () => void;
}

const PROGRESS_STEPS: { label: string; icon: keyof typeof Ionicons.glyphMap }[] = [
  { label: "Order Confirmed", icon: "checkmark-circle" },
  { label: "Being Prepared", icon: "flame" },
  { label: "Out for Delivery", icon: "bicycle" },
  { label: "Delivered", icon: "home" },
];

const QUICK_TRACK_PROMPTS: string[] = [
  "Where is my order right now?",
  "How many minutes until it arrives?",
];

const BAR_BASE_HEIGHTS: number[] = [10, 18, 24, 15, 22, 11];

export default function OrderTrackingScreen({
  userId,
  initialOrder,
  onBackToHome,
}: OrderTrackingScreenProps): React.JSX.Element {
  const audioRecorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const recorderState = useAudioRecorderState(audioRecorder);

  const [order, setOrder] = useState<ActiveOrder>(initialOrder);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [askingVoice, setAskingVoice] = useState<boolean>(false);
  const [isSpeaking, setIsSpeaking] = useState<boolean>(false);
  const [heardText, setHeardText] = useState<string>("");
  const [voiceUpdateText, setVoiceUpdateText] = useState<string>(
    `Order placed with ${initialOrder.restaurant_name}. Tap the mic anytime to hear live delivery updates.`
  );

  // Entrance & ambient glass animations
  const screenOpacity = useRef<Animated.Value>(new Animated.Value(0)).current;
  const screenTranslateY = useRef<Animated.Value>(
    new Animated.Value(20)
  ).current;
  const pinkGlowScale = useRef<Animated.Value>(new Animated.Value(1)).current;
  const cardShimmerX = useRef<Animated.Value>(new Animated.Value(-260)).current;
  const activeStepPulse = useRef<Animated.Value>(new Animated.Value(1)).current;
  const micScale = useRef<Animated.Value>(new Animated.Value(1)).current;

  const barAnims = useRef<Animated.Value[]>(
    BAR_BASE_HEIGHTS.map((): Animated.Value => new Animated.Value(1))
  ).current;

  const speakReply = useCallback((text: string): void => {
    Speech.stop();
    setIsSpeaking(true);
    Speech.speak(text, {
      rate: 0.95,
      pitch: 1.0,
      onDone: (): void => setIsSpeaking(false),
      onStopped: (): void => setIsSpeaking(false),
      onError: (): void => setIsSpeaking(false),
    });
  }, []);

  // Entrance + glass shimmer + active step pulse
  useEffect((): (() => void) => {
    Animated.parallel([
      Animated.timing(screenOpacity, {
        toValue: 1,
        duration: 420,
        easing: Easing.out(Easing.cubic),
        useNativeDriver: true,
      }),
      Animated.spring(screenTranslateY, {
        toValue: 0,
        damping: 18,
        stiffness: 140,
        useNativeDriver: true,
      }),
    ]).start();

    const ambientLoop = Animated.loop(
      Animated.sequence([
        Animated.timing(pinkGlowScale, {
          toValue: 1.12,
          duration: 3200,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: true,
        }),
        Animated.timing(pinkGlowScale, {
          toValue: 1,
          duration: 3200,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: true,
        }),
      ])
    );

    const shimmerLoop = Animated.loop(
      Animated.sequence([
        Animated.delay(2200),
        Animated.timing(cardShimmerX, {
          toValue: 420,
          duration: 1350,
          easing: Easing.inOut(Easing.cubic),
          useNativeDriver: true,
        }),
        Animated.timing(cardShimmerX, {
          toValue: -260,
          duration: 0,
          useNativeDriver: true,
        }),
      ])
    );

    const stepPulseLoop = Animated.loop(
      Animated.sequence([
        Animated.timing(activeStepPulse, {
          toValue: 1.16,
          duration: 900,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: true,
        }),
        Animated.timing(activeStepPulse, {
          toValue: 1,
          duration: 900,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: true,
        }),
      ])
    );

    ambientLoop.start();
    shimmerLoop.start();
    stepPulseLoop.start();

    return (): void => {
      ambientLoop.stop();
      shimmerLoop.stop();
      stepPulseLoop.stop();
      Speech.stop();
    };
  }, [
    activeStepPulse,
    cardShimmerX,
    pinkGlowScale,
    screenOpacity,
    screenTranslateY,
  ]);

  // Waveform animation
  useEffect((): (() => void) => {
    const fast = recorderState.isRecording;
    const loops = barAnims.map((anim: Animated.Value, idx: number) =>
      Animated.loop(
        Animated.sequence([
          Animated.delay(idx * (fast ? 65 : 140)),
          Animated.timing(anim, {
            toValue: fast ? 1.55 : 1.18,
            duration: fast ? 220 : 750,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
          Animated.timing(anim, {
            toValue: fast ? 0.45 : 0.85,
            duration: fast ? 220 : 750,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
        ])
      )
    );
    loops.forEach((l) => l.start());
    return (): void => loops.forEach((l) => l.stop());
  }, [barAnims, recorderState.isRecording]);

  const fetchLatestTracking = useCallback(
    async (speakResult: boolean): Promise<void> => {
      setRefreshing(true);
      try {
        const params = new URLSearchParams({ user_id: userId });
        if (order.order_id) {
          params.append("order_id", order.order_id);
        }
        const res = await fetch(
          `${API_BASE_URL}/order/track?${params.toString()}`
        );
        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Could not refresh tracking.");
        }
        if (data.tracking) {
          setOrder(data.tracking);
        }
        if (data.reply) {
          setVoiceUpdateText(data.reply);
          if (speakResult) {
            speakReply(data.reply);
          }
        }
      } catch (err: unknown) {
        if (speakResult) {
          const msg =
            err instanceof Error ? err.message : "Could not check order status.";
          Alert.alert("Tracking Error", msg);
        }
      } finally {
        setRefreshing(false);
      }
    },
    [order.order_id, speakReply, userId]
  );

  // Auto-poll every 20s until order reaches Delivered (step 3)
  useEffect((): (() => void) => {
    if (order.progress_step >= 3) {
      return (): void => {};
    }
    const timer = setInterval((): void => {
      void fetchLatestTracking(false);
    }, 20000);
    return (): void => clearInterval(timer);
  }, [fetchLatestTracking, order.progress_step]);

  const startRecording = async (): Promise<void> => {
    try {
      Speech.stop();
      setIsSpeaking(false);

      const permission = await AudioModule.requestRecordingPermissionsAsync();
      if (!permission.granted) {
        Alert.alert(
          "Mic Permission Needed",
          "Allow microphone access so you can ask about your delivery."
        );
        return;
      }

      await setAudioModeAsync({
        allowsRecording: true,
        playsInSilentMode: true,
      });

      await audioRecorder.prepareToRecordAsync();
      audioRecorder.record();
    } catch (err: unknown) {
      const msg =
        err instanceof Error ? err.message : "Could not start recording.";
      Alert.alert("Mic Error", msg);
    }
  };

  const stopAndSendTrackingVoice = async (): Promise<void> => {
    setAskingVoice(true);
    try {
      await audioRecorder.stop();
      await setAudioModeAsync({
        allowsRecording: false,
        playsInSilentMode: true,
      });

      const uri = audioRecorder.uri;
      if (!uri) {
        throw new Error("No audio captured. Please try speaking again.");
      }

      const formData = new FormData();
      formData.append("user_id", userId);
      if (order.order_id) {
        formData.append("order_id", order.order_id);
      }
      formData.append("audio", {
        uri,
        name: "track_query.m4a",
        type: "audio/m4a",
      } as unknown as Blob);

      const res = await fetch(`${API_BASE_URL}/order/track-voice`, {
        method: "POST",
        body: formData,
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Could not fetch tracking update.");
      }

      if (data.transcript) {
        setHeardText(data.transcript);
      }
      if (data.tracking) {
        setOrder(data.tracking);
      }
      const reply: string =
        data.reply || "Your order is on the way.";
      setVoiceUpdateText(reply);
      speakReply(reply);
    } catch (err: unknown) {
      const msg =
        err instanceof Error
          ? err.message
          : "Could not reach your PC backend over Tailscale.";
      Alert.alert("Voice Tracking Failed", msg);
    } finally {
      setAskingVoice(false);
    }
  };

  const handleVoiceTap = async (): Promise<void> => {
    if (askingVoice) return;
    if (recorderState.isRecording) {
      await stopAndSendTrackingVoice();
    } else {
      await startRecording();
    }
  };

  const handleQuickPrompt = async (prompt: string): Promise<void> => {
    if (askingVoice) return;
    setAskingVoice(true);
    setHeardText(prompt);
    try {
      const res = await fetch(`${API_BASE_URL}/order/track-voice`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          user_id: userId,
          order_id: order.order_id || undefined,
          text: prompt,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Could not check tracking.");
      }
      if (data.tracking) {
        setOrder(data.tracking);
      }
      const reply: string = data.reply || "Your order is being prepared.";
      setVoiceUpdateText(reply);
      speakReply(reply);
    } catch (err: unknown) {
      const msg =
        err instanceof Error ? err.message : "Tracking request failed.";
      Alert.alert("Tracking Error", msg);
    } finally {
      setAskingVoice(false);
    }
  };

  const handleToggleSpeech = (): void => {
    if (isSpeaking) {
      Speech.stop();
      setIsSpeaking(false);
    } else if (voiceUpdateText) {
      speakReply(voiceUpdateText);
    }
  };

  const getSpeakLabel = (): string => {
    if (askingVoice) return "Checking Live Status...";
    if (recorderState.isRecording) return "Listening... Tap to Ask";
    return "Tap Mic to Ask About Order";
  };

  return (
    <SafeAreaView style={styles.container}>
      {/* Ambient Pink & Cyan Glow Behind Glass */}
      <View style={styles.ambientLayer} pointerEvents="none">
        <Animated.View
          style={[
            styles.pinkOrb,
            { transform: [{ scale: pinkGlowScale }] },
          ]}
        />
        <View style={styles.cyanOrb} />
      </View>

      <ScrollView
        contentContainerStyle={styles.scrollContent}
        showsVerticalScrollIndicator={false}
      >
        <Animated.View
          style={[
            styles.contentWrapper,
            {
              opacity: screenOpacity,
              transform: [{ translateY: screenTranslateY }],
            },
          ]}
        >
          {/* Top Voice Trigger + Refresh Button */}
          <View style={styles.headerArea}>
            <View style={styles.sideSpacer} />

            <Animated.View style={{ transform: [{ scale: micScale }] }}>
              <Pressable
                style={styles.voiceTriggerWrap}
                onPress={handleVoiceTap}
                onPressIn={(): void => {
                  Animated.spring(micScale, {
                    toValue: 0.93,
                    damping: 15,
                    stiffness: 300,
                    useNativeDriver: true,
                  }).start();
                }}
                onPressOut={(): void => {
                  Animated.spring(micScale, {
                    toValue: 1,
                    damping: 14,
                    stiffness: 260,
                    useNativeDriver: true,
                  }).start();
                }}
                disabled={askingVoice}
              >
                <LinearGradient
                  colors={
                    recorderState.isRecording
                      ? (["#F43F5E", "#EC4899", "#D946EF"] as const)
                      : (["#67E8F9", "#38BDF8", "#0EA5E9"] as const)
                  }
                  start={{ x: 0, y: 0 }}
                  end={{ x: 1, y: 1 }}
                  style={styles.wavePill}
                >
                  {askingVoice ? (
                    <ActivityIndicator color="#FFFFFF" size="small" />
                  ) : (
                    <View style={styles.barsRow}>
                      {BAR_BASE_HEIGHTS.map(
                        (h: number, i: number): React.JSX.Element => (
                          <Animated.View
                            key={`tbar_${i}`}
                            style={[
                              styles.waveBar,
                              {
                                height: h,
                                transform: [{ scaleY: barAnims[i] }],
                              },
                            ]}
                          />
                        )
                      )}
                    </View>
                  )}
                </LinearGradient>

                <View style={styles.micBadge}>
                  <Ionicons
                    name={recorderState.isRecording ? "stop" : "mic"}
                    size={26}
                    color={recorderState.isRecording ? "#E11D48" : "#2563EB"}
                  />
                </View>
              </Pressable>
            </Animated.View>

            <Pressable
              style={styles.refreshBtn}
              onPress={(): void => {
                void fetchLatestTracking(true);
              }}
              disabled={refreshing}
            >
              {refreshing ? (
                <ActivityIndicator size="small" color="#7E22CE" />
              ) : (
                <Ionicons name="refresh" size={20} color="#7E22CE" />
              )}
            </Pressable>
          </View>

          <Text style={styles.speakLabel}>{getSpeakLabel()}</Text>

          {/* Voice-Over Status Bubble Card */}
          <View style={styles.glassCardOuter}>
            <BlurView intensity={65} tint="light" style={styles.voiceCardGlass}>
              <Animated.View
                pointerEvents="none"
                style={[
                  styles.shimmerOverlay,
                  {
                    transform: [
                      { translateX: cardShimmerX },
                      { rotate: "20deg" },
                    ],
                  },
                ]}
              >
                <LinearGradient
                  colors={
                    [
                      "rgba(255,255,255,0)",
                      "rgba(255,255,255,0.55)",
                      "rgba(255,255,255,0)",
                    ] as const
                  }
                  start={{ x: 0, y: 0 }}
                  end={{ x: 1, y: 0 }}
                  style={styles.shimmerBand}
                />
              </Animated.View>

              {heardText ? (
                <Text style={styles.heardPrompt}>You asked: "{heardText}"</Text>
              ) : null}

              <View style={styles.voiceReplyRow}>
                <Text style={styles.voiceReplyText}>{voiceUpdateText}</Text>
                <Pressable
                  onPress={handleToggleSpeech}
                  style={styles.speakerBtn}
                >
                  <Ionicons
                    name={isSpeaking ? "volume-mute" : "volume-high"}
                    size={22}
                    color="#FFFFFF"
                  />
                </Pressable>
              </View>

              <View style={styles.quickPillsRow}>
                {QUICK_TRACK_PROMPTS.map(
                  (prompt: string, idx: number): React.JSX.Element => (
                    <Pressable
                      key={`qtrack_${idx}`}
                      style={styles.quickPill}
                      onPress={(): void => {
                        void handleQuickPrompt(prompt);
                      }}
                      disabled={askingVoice}
                    >
                      <Text style={styles.quickPillText}>{prompt}</Text>
                    </Pressable>
                  )
                )}
              </View>
            </BlurView>
          </View>

          {/* Live Delivery Progress Card */}
          <View style={styles.trackerCardOuter}>
            <BlurView intensity={60} tint="light" style={styles.trackerGlass}>
              <View style={styles.etaHeader}>
                <View>
                  <Text style={styles.etaCaption}>Estimated Arrival</Text>
                  <Text style={styles.etaValue}>{order.eta}</Text>
                </View>
                <View style={styles.statusPill}>
                  <Text style={styles.statusPillText}>{order.status}</Text>
                </View>
              </View>

              <Text style={styles.restaurantHeading}>
                {order.restaurant_name}
              </Text>
              {order.rider_name ? (
                <Text style={styles.riderLine}>
                  Delivery Partner: {order.rider_name}
                </Text>
              ) : null}

              <View style={styles.stepsContainer}>
                {PROGRESS_STEPS.map(
                  (
                    stepItem: {
                      label: string;
                      icon: keyof typeof Ionicons.glyphMap;
                    },
                    index: number
                  ): React.JSX.Element => {
                    const isDone = index <= order.progress_step;
                    const isCurrent = index === order.progress_step;
                    return (
                      <View key={stepItem.label} style={styles.stepRow}>
                        <Animated.View
                          style={[
                            styles.stepCircle,
                            isDone && styles.stepCircleDone,
                            isCurrent && {
                              transform: [{ scale: activeStepPulse }],
                            },
                          ]}
                        >
                          <Ionicons
                            name={stepItem.icon}
                            size={18}
                            color={isDone ? "#FFFFFF" : "#94A3B8"}
                          />
                        </Animated.View>
                        <Text
                          style={[
                            styles.stepLabel,
                            isDone && styles.stepLabelDone,
                          ]}
                        >
                          {stepItem.label}
                        </Text>
                      </View>
                    );
                  }
                )}
              </View>
            </BlurView>
          </View>

          {/* Order Receipt Summary */}
          <View style={styles.receiptCardOuter}>
            <BlurView intensity={55} tint="light" style={styles.receiptGlass}>
              <View style={styles.receiptHeaderRow}>
                <Text style={styles.receiptTitle}>Cash on Delivery</Text>
                <Text style={styles.receiptAmount}>
                  ₹{order.total_amount}
                </Text>
              </View>
              {order.items.map(
                (item: OrderItem, idx: number): React.JSX.Element => (
                  <Text key={`ritem_${idx}`} style={styles.receiptItemText}>
                    • {item.name} x {item.quantity}
                  </Text>
                )
              )}
            </BlurView>
          </View>

          {/* Order Something Else Button */}
          <Pressable style={styles.newOrderBtn} onPress={onBackToHome}>
            <Ionicons name="add-circle-outline" size={20} color="#6B21A8" />
            <Text style={styles.newOrderBtnText}>Order More Food</Text>
          </Pressable>
        </Animated.View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: "#FDFCFE",
  },
  ambientLayer: {
    position: "absolute",
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    overflow: "hidden",
  },
  pinkOrb: {
    position: "absolute",
    top: 40,
    alignSelf: "center",
    width: 340,
    height: 340,
    borderRadius: 170,
    backgroundColor: "rgba(244, 114, 182, 0.24)",
  },
  cyanOrb: {
    position: "absolute",
    top: -10,
    left: "26%",
    width: 190,
    height: 190,
    borderRadius: 95,
    backgroundColor: "rgba(56, 189, 248, 0.16)",
  },
  scrollContent: {
    flexGrow: 1,
    paddingHorizontal: 22,
    paddingTop: 10,
    paddingBottom: 30,
  },
  contentWrapper: {
    flex: 1,
  },
  headerArea: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
    marginTop: 4,
  },
  sideSpacer: {
    width: 44,
  },
  voiceTriggerWrap: {
    alignItems: "center",
    justifyContent: "center",
    paddingTop: 4,
    paddingBottom: 6,
  },
  wavePill: {
    width: 108,
    height: 46,
    borderRadius: 14,
    justifyContent: "center",
    alignItems: "center",
    elevation: 6,
    shadowColor: "#0EA5E9",
    shadowOpacity: 0.3,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: 5 },
  },
  barsRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  waveBar: {
    width: 5,
    borderRadius: 3,
    backgroundColor: "#FFFFFF",
  },
  micBadge: {
    marginTop: -6,
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: "rgba(255, 255, 255, 0.9)",
    justifyContent: "center",
    alignItems: "center",
    borderWidth: 1.5,
    borderColor: "#FFFFFF",
    elevation: 4,
  },
  refreshBtn: {
    marginTop: 8,
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: "rgba(255, 255, 255, 0.85)",
    justifyContent: "center",
    alignItems: "center",
    borderWidth: 1.5,
    borderColor: "#FFFFFF",
    elevation: 3,
  },
  speakLabel: {
    fontSize: 18,
    fontWeight: "800",
    color: "#6B21A8",
    marginTop: 4,
    marginBottom: 10,
  },
  glassCardOuter: {
    borderRadius: 22,
    overflow: "hidden",
    borderWidth: 1.5,
    borderColor: "rgba(255, 255, 255, 0.9)",
    backgroundColor: "rgba(255, 255, 255, 0.75)",
    elevation: 5,
    shadowColor: "#EC4899",
    shadowOpacity: 0.12,
    shadowRadius: 16,
    shadowOffset: { width: 0, height: 6 },
  },
  voiceCardGlass: {
    padding: 18,
  },
  shimmerOverlay: {
    position: "absolute",
    top: -40,
    bottom: -40,
    left: 0,
    width: 90,
  },
  shimmerBand: {
    flex: 1,
  },
  heardPrompt: {
    fontSize: 13,
    fontWeight: "600",
    color: "#9333EA",
    marginBottom: 6,
  },
  voiceReplyRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
  },
  voiceReplyText: {
    flex: 1,
    fontSize: 17,
    fontWeight: "600",
    color: "#0F172A",
    lineHeight: 24,
  },
  speakerBtn: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: "#A21CAF",
    justifyContent: "center",
    alignItems: "center",
    elevation: 3,
  },
  quickPillsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
    marginTop: 14,
  },
  quickPill: {
    backgroundColor: "rgba(243, 232, 255, 0.9)",
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: "rgba(216, 180, 254, 0.8)",
  },
  quickPillText: {
    fontSize: 13,
    fontWeight: "700",
    color: "#6B21A8",
  },
  trackerCardOuter: {
    marginTop: 16,
    borderRadius: 22,
    overflow: "hidden",
    borderWidth: 1.5,
    borderColor: "rgba(255, 255, 255, 0.9)",
    backgroundColor: "rgba(255, 255, 255, 0.78)",
    elevation: 4,
  },
  trackerGlass: {
    padding: 20,
  },
  etaHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  etaCaption: {
    fontSize: 13,
    fontWeight: "700",
    color: "#64748B",
    textTransform: "uppercase",
    letterSpacing: 0.4,
  },
  etaValue: {
    fontSize: 28,
    fontWeight: "900",
    color: "#0F172A",
    marginTop: 2,
  },
  statusPill: {
    backgroundColor: "#DCFCE7",
    paddingHorizontal: 14,
    paddingVertical: 6,
    borderRadius: 999,
  },
  statusPillText: {
    fontSize: 14,
    fontWeight: "800",
    color: "#15803D",
  },
  restaurantHeading: {
    fontSize: 18,
    fontWeight: "800",
    color: "#1E293B",
    marginTop: 10,
  },
  riderLine: {
    fontSize: 14,
    fontWeight: "600",
    color: "#7E22CE",
    marginTop: 3,
  },
  stepsContainer: {
    marginTop: 18,
    gap: 14,
  },
  stepRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
  },
  stepCircle: {
    width: 34,
    height: 34,
    borderRadius: 17,
    backgroundColor: "#E2E8F0",
    justifyContent: "center",
    alignItems: "center",
  },
  stepCircleDone: {
    backgroundColor: "#A21CAF",
  },
  stepLabel: {
    fontSize: 16,
    fontWeight: "600",
    color: "#94A3B8",
  },
  stepLabelDone: {
    color: "#0F172A",
    fontWeight: "700",
  },
  receiptCardOuter: {
    marginTop: 16,
    borderRadius: 20,
    overflow: "hidden",
    borderWidth: 1.5,
    borderColor: "rgba(226, 232, 240, 0.9)",
    backgroundColor: "rgba(255, 255, 255, 0.72)",
  },
  receiptGlass: {
    padding: 18,
    gap: 6,
  },
  receiptHeaderRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 4,
  },
  receiptTitle: {
    fontSize: 16,
    fontWeight: "800",
    color: "#334155",
  },
  receiptAmount: {
    fontSize: 20,
    fontWeight: "900",
    color: "#0F172A",
  },
  receiptItemText: {
    fontSize: 15,
    fontWeight: "500",
    color: "#475569",
  },
  newOrderBtn: {
    marginTop: 18,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 8,
    paddingVertical: 14,
    borderRadius: 16,
    backgroundColor: "rgba(243, 232, 255, 0.85)",
    borderWidth: 1,
    borderColor: "rgba(216, 180, 254, 0.9)",
  },
  newOrderBtnText: {
    fontSize: 16,
    fontWeight: "800",
    color: "#6B21A8",
  },
});