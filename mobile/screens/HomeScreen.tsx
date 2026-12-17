import React, { useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Alert,
  Animated,
  Easing,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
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
import { ActiveOrder } from "./OrderTrackingScreen";

interface HomeScreenProps {
  userId: string;
  onSwitchAccount: () => void;
  onOrderPlaced: (order: ActiveOrder) => void;
}

interface CartItem {
  name: string;
  quantity: number;
  price: number;
}

interface PendingOrder {
  restaurant_name: string;
  delivery_address: string;
  items: CartItem[];
  total_amount: number;
  payment_method: string;
}

const SUGGESTIONS: string[] = [
  "What about top rated restaurants",
  "What about famous near you",
  "How about faster delivering one",
];

const BAR_BASE_HEIGHTS: number[] = [10, 18, 24, 15, 22, 11];

export default function HomeScreen({
  userId,
  onSwitchAccount,
  onOrderPlaced,
}: HomeScreenProps): React.JSX.Element {
  const audioRecorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const recorderState = useAudioRecorderState(audioRecorder);

  const [typedQuery, setTypedQuery] = useState<string>("");
  const [processing, setProcessing] = useState<boolean>(false);
  const [confirmingOrder, setConfirmingOrder] = useState<boolean>(false);
  const [isSpeaking, setIsSpeaking] = useState<boolean>(false);
  const [assistantNote, setAssistantNote] = useState<string>(
    "Tap the mic above or pick a quick suggestion."
  );
  const [pendingOrder, setPendingOrder] = useState<PendingOrder | null>(null);

  // Entrance animations
  const screenOpacity = useRef<Animated.Value>(new Animated.Value(0)).current;
  const screenTranslateY = useRef<Animated.Value>(
    new Animated.Value(20)
  ).current;

  // Ambient floating glass glow orbs
  const pinkGlowScale = useRef<Animated.Value>(new Animated.Value(1)).current;
  const pinkGlowShift = useRef<Animated.Value>(new Animated.Value(0)).current;
  const cyanGlowShift = useRef<Animated.Value>(new Animated.Value(0)).current;

  // Diagonal glass sheen sweep
  const cardShimmerX = useRef<Animated.Value>(new Animated.Value(-260)).current;
  const confirmShimmerX = useRef<Animated.Value>(
    new Animated.Value(-180)
  ).current;

  // Voice button + live waveform bar animations
  const micScale = useRef<Animated.Value>(new Animated.Value(1)).current;
  const confirmScale = useRef<Animated.Value>(new Animated.Value(1)).current;
  const voiceHaloScale = useRef<Animated.Value>(new Animated.Value(1)).current;
  const voiceHaloOpacity = useRef<Animated.Value>(
    new Animated.Value(0.25)
  ).current;

  const barAnims = useRef<Animated.Value[]>(
    BAR_BASE_HEIGHTS.map((): Animated.Value => new Animated.Value(1))
  ).current;

  // Mount entrance + continuous glass shimmer & ambient aurora drift
  useEffect((): (() => void) => {
    Animated.parallel([
      Animated.timing(screenOpacity, {
        toValue: 1,
        duration: 450,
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

    const ambientLoop: Animated.CompositeAnimation = Animated.loop(
      Animated.sequence([
        Animated.parallel([
          Animated.timing(pinkGlowScale, {
            toValue: 1.12,
            duration: 3400,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
          Animated.timing(pinkGlowShift, {
            toValue: 16,
            duration: 3400,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
          Animated.timing(cyanGlowShift, {
            toValue: -18,
            duration: 3400,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
        ]),
        Animated.parallel([
          Animated.timing(pinkGlowScale, {
            toValue: 1,
            duration: 3400,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
          Animated.timing(pinkGlowShift, {
            toValue: 0,
            duration: 3400,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
          Animated.timing(cyanGlowShift, {
            toValue: 0,
            duration: 3400,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
        ]),
      ])
    );

    const cardShimmerLoop: Animated.CompositeAnimation = Animated.loop(
      Animated.sequence([
        Animated.delay(2400),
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

    const confirmShimmerLoop: Animated.CompositeAnimation = Animated.loop(
      Animated.sequence([
        Animated.delay(1800),
        Animated.timing(confirmShimmerX, {
          toValue: 260,
          duration: 1100,
          easing: Easing.inOut(Easing.quad),
          useNativeDriver: true,
        }),
        Animated.timing(confirmShimmerX, {
          toValue: -180,
          duration: 0,
          useNativeDriver: true,
        }),
      ])
    );

    ambientLoop.start();
    cardShimmerLoop.start();
    confirmShimmerLoop.start();

    return (): void => {
      ambientLoop.stop();
      cardShimmerLoop.stop();
      confirmShimmerLoop.stop();
    };
  }, [
    cardShimmerX,
    confirmShimmerX,
    cyanGlowShift,
    pinkGlowScale,
    pinkGlowShift,
    screenOpacity,
    screenTranslateY,
  ]);

  // Animate waveform bars + halo (gentle idle pulse vs energetic recording bounce)
  useEffect((): (() => void) => {
    const fast = recorderState.isRecording;

    const barLoops: Animated.CompositeAnimation[] = barAnims.map(
      (anim: Animated.Value, idx: number): Animated.CompositeAnimation =>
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

    const haloLoop: Animated.CompositeAnimation = Animated.loop(
      Animated.sequence([
        Animated.parallel([
          Animated.timing(voiceHaloScale, {
            toValue: fast ? 1.45 : 1.18,
            duration: fast ? 650 : 1800,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
          Animated.timing(voiceHaloOpacity, {
            toValue: fast ? 0.55 : 0.16,
            duration: fast ? 650 : 1800,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
        ]),
        Animated.parallel([
          Animated.timing(voiceHaloScale, {
            toValue: 1,
            duration: fast ? 650 : 1800,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
          Animated.timing(voiceHaloOpacity, {
            toValue: fast ? 0.22 : 0.32,
            duration: fast ? 650 : 1800,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
        ]),
      ])
    );

    barLoops.forEach((loop: Animated.CompositeAnimation): void => loop.start());
    haloLoop.start();

    return (): void => {
      barLoops.forEach((loop: Animated.CompositeAnimation): void =>
        loop.stop()
      );
      haloLoop.stop();
    };
  }, [barAnims, recorderState.isRecording, voiceHaloOpacity, voiceHaloScale]);

  const speakReply = (text: string): void => {
    Speech.stop();
    setIsSpeaking(true);
    Speech.speak(text, {
      rate: 0.95,
      pitch: 1.0,
      onDone: (): void => setIsSpeaking(false),
      onStopped: (): void => setIsSpeaking(false),
      onError: (): void => setIsSpeaking(false),
    });
  };

  const handleToggleSpeech = (): void => {
    if (isSpeaking) {
      Speech.stop();
      setIsSpeaking(false);
    } else if (assistantNote) {
      speakReply(assistantNote);
    }
  };

  const startRecording = async (): Promise<void> => {
    try {
      Speech.stop();
      setIsSpeaking(false);

      const permission = await AudioModule.requestRecordingPermissionsAsync();
      if (!permission.granted) {
        Alert.alert(
          "Mic Permission Needed",
          "Allow microphone access so Aura Dine can hear your order."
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

  const stopAndSendRecording = async (): Promise<void> => {
    setProcessing(true);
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
      formData.append("audio", {
        uri,
        name: "voice_turn.m4a",
        type: "audio/m4a",
      } as unknown as Blob);

      const res = await fetch(`${API_BASE_URL}/voice-turn`, {
        method: "POST",
        body: formData,
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Backend could not process audio.");
      }

      if (data.transcript) {
        setTypedQuery(data.transcript);
      }

      const replyText: string =
        data.reply || "Updated your search. Let me know what to add.";
      setAssistantNote(replyText);
      if (data.pending_order !== undefined) {
        setPendingOrder(data.pending_order);
      }
      speakReply(replyText);

      if (data.redirect_to === "tracking" && data.active_order) {
        onOrderPlaced(data.active_order as ActiveOrder);
      }
    } catch (err: unknown) {
      const msg =
        err instanceof Error
          ? err.message
          : "Could not reach your PC backend over Tailscale.";
      Alert.alert("Voice Request Failed", msg);
    } finally {
      setProcessing(false);
    }
  };

  const sendTextPrompt = async (prompt: string): Promise<void> => {
    const clean = prompt.trim();
    if (!clean || processing) return;

    Speech.stop();
    setIsSpeaking(false);
    setProcessing(true);

    try {
      const res = await fetch(`${API_BASE_URL}/text-turn`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: userId, text: clean }),
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Could not process your request.");
      }

      const replyText: string =
        data.reply || "Here is what I found on Swiggy.";
      setAssistantNote(replyText);
      if (data.pending_order !== undefined) {
        setPendingOrder(data.pending_order);
      }
      setTypedQuery("");
      speakReply(replyText);

      if (data.redirect_to === "tracking" && data.active_order) {
        onOrderPlaced(data.active_order as ActiveOrder);
      }
    } catch (err: unknown) {
      const msg =
        err instanceof Error
          ? err.message
          : "Could not reach your PC backend over Tailscale.";
      Alert.alert("Request Failed", msg);
    } finally {
      setProcessing(false);
    }
  };

  const handleVoiceTap = async (): Promise<void> => {
    if (processing || confirmingOrder) return;
    if (recorderState.isRecording) {
      await stopAndSendRecording();
    } else {
      await startRecording();
    }
  };

  const handleSendTyped = (): void => {
    void sendTextPrompt(typedQuery);
  };

  const handleSuggestionPress = (suggestion: string): void => {
    setTypedQuery(suggestion);
    void sendTextPrompt(suggestion);
  };

  const handleConfirmOrder = async (): Promise<void> => {
    if (!pendingOrder || pendingOrder.items.length === 0) {
      Alert.alert(
        "Cart is Empty",
        "Speak or type what you want to eat first, then tap Confirm to place your COD order."
      );
      return;
    }

    setConfirmingOrder(true);
    try {
      const res = await fetch(`${API_BASE_URL}/confirm-order`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: userId }),
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Could not place order.");
      }

      const confirmationText: string =
        data.reply || "Your Cash on Delivery order has been placed on Swiggy!";
      setPendingOrder(null);
      setAssistantNote(confirmationText);
      speakReply(confirmationText);

      if (data.redirect_to === "tracking" && data.active_order) {
        onOrderPlaced(data.active_order as ActiveOrder);
      } else {
        Alert.alert("Order Placed!", confirmationText);
      }
    } catch (err: unknown) {
      const msg =
        err instanceof Error ? err.message : "Order confirmation failed.";
      Alert.alert("Order Error", msg);
    } finally {
      setConfirmingOrder(false);
    }
  };

  const handleAvatarPress = (): void => {
    Alert.alert(
      `Profile: ${userId}`,
      "Choose an action for this Swiggy session:",
      [
        {
          text: "Reset Chat",
          onPress: (): void => {
            Speech.stop();
            setIsSpeaking(false);
            setPendingOrder(null);
            setTypedQuery("");
            setAssistantNote(
              "Fresh start! Tap the mic and tell me what to order."
            );
            void fetch(`${API_BASE_URL}/reset-session`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ user_id: userId }),
            }).catch((): void => {});
          },
        },
        {
          text: "Switch Account",
          style: "destructive",
          onPress: onSwitchAccount,
        },
        { text: "Cancel", style: "cancel" },
      ]
    );
  };

  const handleMicPressIn = (): void => {
    Animated.spring(micScale, {
      toValue: 0.93,
      damping: 15,
      stiffness: 300,
      useNativeDriver: true,
    }).start();
  };

  const handleMicPressOut = (): void => {
    Animated.spring(micScale, {
      toValue: 1,
      damping: 14,
      stiffness: 260,
      useNativeDriver: true,
    }).start();
  };

  const handleConfirmPressIn = (): void => {
    Animated.spring(confirmScale, {
      toValue: 0.95,
      damping: 15,
      stiffness: 300,
      useNativeDriver: true,
    }).start();
  };

  const handleConfirmPressOut = (): void => {
    Animated.spring(confirmScale, {
      toValue: 1,
      damping: 14,
      stiffness: 260,
      useNativeDriver: true,
    }).start();
  };

  const getSpeakLabel = (): string => {
    if (processing) return "Checking Swiggy...";
    if (recorderState.isRecording) return "Listening... Tap to Stop";
    return "Tap Here to Speak";
  };

  const initials = userId.slice(0, 2).toUpperCase();
  const displayAmount = pendingOrder ? `${pendingOrder.total_amount}` : "0";

  return (
    <SafeAreaView style={styles.container}>
      {/* Animated Soft Pink & Cyan Aurora Glow Behind Glass */}
      <View style={styles.ambientLayer} pointerEvents="none">
        <Animated.View
          style={[
            styles.pinkOrb,
            {
              transform: [
                { scale: pinkGlowScale },
                { translateY: pinkGlowShift },
              ],
            },
          ]}
        />
        <Animated.View
          style={[
            styles.cyanOrb,
            {
              transform: [{ translateX: cyanGlowShift }],
            },
          ]}
        />
        <View style={styles.lavenderOrb} />
      </View>

      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <ScrollView
          contentContainerStyle={styles.scrollContent}
          keyboardShouldPersistTaps="handled"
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
            {/* Top Voice Emblem + Profile Avatar */}
            <View style={styles.headerArea}>
              <View style={styles.avatarSpacer} />

              {/* Center Cyan Waveform + Search Emblem (Voice Trigger) */}
              <Animated.View style={{ transform: [{ scale: micScale }] }}>
                <Pressable
                  style={styles.voiceTriggerWrap}
                  onPress={handleVoiceTap}
                  onPressIn={handleMicPressIn}
                  onPressOut={handleMicPressOut}
                  disabled={processing}
                >
                  <Animated.View
                    style={[
                      styles.voiceHalo,
                      {
                        opacity: voiceHaloOpacity,
                        transform: [{ scale: voiceHaloScale }],
                      },
                    ]}
                  />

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
                    {processing ? (
                      <ActivityIndicator color="#FFFFFF" size="small" />
                    ) : (
                      <View style={styles.barsRow}>
                        {BAR_BASE_HEIGHTS.map(
                          (h: number, i: number): React.JSX.Element => (
                            <Animated.View
                              key={`bar_${i}`}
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

                  <View style={styles.searchBadge}>
                    <Ionicons
                      name={recorderState.isRecording ? "stop" : "search"}
                      size={28}
                      color={recorderState.isRecording ? "#E11D48" : "#2563EB"}
                    />
                  </View>
                </Pressable>
              </Animated.View>

              {/* Top-Right Profile Avatar */}
              <Pressable style={styles.avatarBtn} onPress={handleAvatarPress}>
                <LinearGradient
                  colors={["#F472B6", "#9333EA"] as const}
                  style={styles.avatarRing}
                >
                  <View style={styles.avatarInner}>
                    <Text style={styles.avatarInitials}>{initials}</Text>
                  </View>
                </LinearGradient>
              </Pressable>
            </View>

            {/* "Tap Here to Speak" Label */}
            <Pressable onPress={handleVoiceTap} style={styles.speakLabelRow}>
              <Text style={styles.speakLabel}>{getSpeakLabel()}</Text>
            </Pressable>

            {/* Frosted Glass Input Box */}
            <View style={styles.glassCardOuter}>
              <BlurView intensity={65} tint="light" style={styles.inputGlass}>
                {/* Diagonal Liquid Glass Shimmer */}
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

                <TextInput
                  style={styles.textInput}
                  value={typedQuery}
                  onChangeText={setTypedQuery}
                  placeholder="Start typing or press the mic above"
                  placeholderTextColor="#94A3B8"
                  multiline
                  returnKeyType="send"
                  onSubmitEditing={handleSendTyped}
                />

                <Pressable
                  style={[
                    styles.sendCircle,
                    typedQuery.trim().length > 0 && styles.sendCircleActive,
                  ]}
                  onPress={handleSendTyped}
                  disabled={processing || typedQuery.trim().length === 0}
                >
                  <Ionicons
                    name="arrow-up"
                    size={22}
                    color={typedQuery.trim().length > 0 ? "#FFFFFF" : "#64748B"}
                  />
                </Pressable>
              </BlurView>
            </View>

            {/* Frosted Glass Suggestions & Assistant Reply Card */}
            <View style={styles.suggestionsOuter}>
              <BlurView
                intensity={55}
                tint="light"
                style={styles.suggestionsGlass}
              >
                <View style={styles.topDivider} />

                {SUGGESTIONS.map(
                  (item: string, idx: number): React.JSX.Element => (
                    <Pressable
                      key={`sug_${idx}`}
                      style={({ pressed }: { pressed: boolean }) => [
                        styles.suggestionRow,
                        pressed ? styles.suggestionRowPressed : null,
                      ]}
                      onPress={(): void => handleSuggestionPress(item)}
                      disabled={processing}
                    >
                      <Ionicons
                        name="star-outline"
                        size={20}
                        color="#1E293B"
                        style={styles.starIcon}
                      />
                      <Text style={styles.suggestionText}>{item}</Text>
                      <Ionicons
                        name="arrow-up-outline"
                        size={18}
                        color="#475569"
                      />
                    </Pressable>
                  )
                )}

                <View style={styles.assistantFooter}>
                  <Text style={styles.assistantFooterText} numberOfLines={3}>
                    {assistantNote}
                  </Text>
                  <Pressable
                    onPress={handleToggleSpeech}
                    style={styles.speakIconBtn}
                  >
                    <Ionicons
                      name={isSpeaking ? "volume-mute" : "volume-high"}
                      size={18}
                      color="#9333EA"
                    />
                  </Pressable>
                </View>
              </BlurView>
            </View>

            {/* Frosted Glass "Your Order" Card */}
            <View style={styles.orderCardOuter}>
              <BlurView intensity={60} tint="light" style={styles.orderGlass}>
                <Text style={styles.orderTitle}>Your Order</Text>

                {pendingOrder?.restaurant_name ? (
                  <Text style={styles.orderRestaurant}>
                    {pendingOrder.restaurant_name}
                  </Text>
                ) : null}

                <View style={styles.amountRow}>
                  <Text style={styles.currencySymbol}>₹</Text>
                  <Text style={styles.amountText}>{displayAmount}</Text>
                </View>

                <View style={styles.itemsList}>
                  {pendingOrder && pendingOrder.items.length > 0 ? (
                    pendingOrder.items.map(
                      (item: CartItem, idx: number): React.JSX.Element => (
                        <View
                          key={`${item.name}_${idx}`}
                          style={styles.bulletRow}
                        >
                          <View style={styles.bulletDot} />
                          <Text style={styles.bulletText}>
                            {item.name} x {item.quantity}
                          </Text>
                        </View>
                      )
                    )
                  ) : (
                    <View style={styles.emptyItemsWrap}>
                      <View style={styles.bulletRow}>
                        <View style={styles.bulletDotMuted} />
                        <Text style={styles.bulletTextMuted}>
                          No items in cart yet
                        </Text>
                      </View>
                      <View style={styles.bulletRow}>
                        <View style={styles.bulletDotMuted} />
                        <Text style={styles.bulletTextMuted}>
                          Cash on Delivery • Max ₹1,000
                        </Text>
                      </View>
                    </View>
                  )}
                </View>
              </BlurView>
            </View>

            {/* Glossy Purple Glass "Confirm" Button */}
            <Animated.View
              style={[
                styles.confirmWrap,
                { transform: [{ scale: confirmScale }] },
              ]}
            >
              <Pressable
                onPress={handleConfirmOrder}
                onPressIn={handleConfirmPressIn}
                onPressOut={handleConfirmPressOut}
                disabled={confirmingOrder}
                style={styles.confirmPressable}
              >
                <LinearGradient
                  colors={["#D946EF", "#A21CAF", "#7E22CE"] as const}
                  start={{ x: 0, y: 0 }}
                  end={{ x: 1, y: 1 }}
                  style={styles.confirmGradient}
                >
                  {/* Animated Glass Highlight Sweep */}
                  <Animated.View
                    pointerEvents="none"
                    style={[
                      styles.confirmShimmer,
                      {
                        transform: [
                          { translateX: confirmShimmerX },
                          { rotate: "22deg" },
                        ],
                      },
                    ]}
                  >
                    <LinearGradient
                      colors={
                        [
                          "rgba(255,255,255,0)",
                          "rgba(255,255,255,0.45)",
                          "rgba(255,255,255,0)",
                        ] as const
                      }
                      start={{ x: 0, y: 0 }}
                      end={{ x: 1, y: 0 }}
                      style={styles.shimmerBand}
                    />
                  </Animated.View>

                  {confirmingOrder ? (
                    <ActivityIndicator color="#FFFFFF" size="small" />
                  ) : (
                    <Text style={styles.confirmText}>Confirm</Text>
                  )}
                </LinearGradient>
              </Pressable>
            </Animated.View>
          </Animated.View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: "#FDFCFE",
  },
  flex: {
    flex: 1,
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
  lavenderOrb: {
    position: "absolute",
    bottom: 40,
    right: -40,
    width: 240,
    height: 240,
    borderRadius: 120,
    backgroundColor: "rgba(192, 132, 252, 0.15)",
  },
  scrollContent: {
    flexGrow: 1,
    paddingHorizontal: 22,
    paddingTop: 10,
    paddingBottom: 28,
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
  avatarSpacer: {
    width: 44,
  },
  voiceTriggerWrap: {
    alignItems: "center",
    justifyContent: "center",
    paddingTop: 4,
    paddingBottom: 8,
  },
  voiceHalo: {
    position: "absolute",
    width: 112,
    height: 112,
    borderRadius: 56,
    backgroundColor: "rgba(244, 114, 182, 0.34)",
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
  searchBadge: {
    marginTop: -6,
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: "rgba(255, 255, 255, 0.85)",
    justifyContent: "center",
    alignItems: "center",
    borderWidth: 1.5,
    borderColor: "rgba(255, 255, 255, 0.95)",
    elevation: 4,
    shadowColor: "#2563EB",
    shadowOpacity: 0.2,
    shadowRadius: 8,
    shadowOffset: { width: 0, height: 3 },
  },
  avatarBtn: {
    marginTop: 8,
  },
  avatarRing: {
    width: 46,
    height: 46,
    borderRadius: 23,
    padding: 2.5,
    justifyContent: "center",
    alignItems: "center",
    elevation: 4,
    shadowColor: "#9333EA",
    shadowOpacity: 0.25,
    shadowRadius: 8,
    shadowOffset: { width: 0, height: 3 },
  },
  avatarInner: {
    width: "100%",
    height: "100%",
    borderRadius: 20,
    backgroundColor: "#FFFFFF",
    justifyContent: "center",
    alignItems: "center",
  },
  avatarInitials: {
    fontSize: 15,
    fontWeight: "800",
    color: "#7E22CE",
  },
  speakLabelRow: {
    marginTop: 4,
    marginBottom: 10,
  },
  speakLabel: {
    fontSize: 18,
    fontWeight: "800",
    color: "#6B21A8",
    letterSpacing: -0.2,
  },
  glassCardOuter: {
    borderRadius: 22,
    overflow: "hidden",
    borderWidth: 1.5,
    borderColor: "rgba(255, 255, 255, 0.9)",
    backgroundColor: "rgba(255, 255, 255, 0.72)",
    elevation: 6,
    shadowColor: "#EC4899",
    shadowOpacity: 0.12,
    shadowRadius: 16,
    shadowOffset: { width: 0, height: 6 },
    zIndex: 2,
  },
  inputGlass: {
    paddingHorizontal: 18,
    paddingTop: 14,
    paddingBottom: 12,
    minHeight: 112,
    justifyContent: "space-between",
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
  textInput: {
    fontSize: 16,
    color: "#1E293B",
    lineHeight: 22,
    minHeight: 46,
    textAlignVertical: "top",
  },
  sendCircle: {
    alignSelf: "center",
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: "rgba(203, 213, 225, 0.7)",
    borderWidth: 1,
    borderColor: "rgba(148, 163, 184, 0.45)",
    justifyContent: "center",
    alignItems: "center",
    marginTop: 4,
  },
  sendCircleActive: {
    backgroundColor: "#A21CAF",
    borderColor: "#D946EF",
  },
  suggestionsOuter: {
    marginTop: -12,
    paddingTop: 12,
    borderBottomLeftRadius: 20,
    borderBottomRightRadius: 20,
    borderTopLeftRadius: 10,
    borderTopRightRadius: 10,
    overflow: "hidden",
    borderWidth: 1.2,
    borderColor: "rgba(255, 255, 255, 0.85)",
    backgroundColor: "rgba(255, 255, 255, 0.68)",
    elevation: 4,
    shadowColor: "#0F172A",
    shadowOpacity: 0.07,
    shadowRadius: 14,
    shadowOffset: { width: 0, height: 6 },
  },
  suggestionsGlass: {
    paddingHorizontal: 16,
    paddingBottom: 14,
    paddingTop: 10,
  },
  topDivider: {
    height: 1,
    backgroundColor: "rgba(226, 232, 240, 0.8)",
    marginBottom: 8,
  },
  suggestionRow: {
    flexDirection: "row",
    alignItems: "center",
    paddingVertical: 11,
    paddingHorizontal: 6,
    borderRadius: 12,
  },
  suggestionRowPressed: {
    backgroundColor: "rgba(244, 114, 182, 0.12)",
  },
  starIcon: {
    marginRight: 12,
  },
  suggestionText: {
    flex: 1,
    fontSize: 16,
    color: "#1E293B",
    fontWeight: "500",
    lineHeight: 22,
    paddingRight: 8,
  },
  assistantFooter: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginTop: 6,
    paddingTop: 8,
    paddingLeft: 32,
    borderTopWidth: 1,
    borderTopColor: "rgba(226, 232, 240, 0.65)",
    gap: 8,
  },
  assistantFooterText: {
    flex: 1,
    fontSize: 13,
    color: "#64748B",
    lineHeight: 18,
  },
  speakIconBtn: {
    width: 32,
    height: 32,
    borderRadius: 16,
    backgroundColor: "rgba(243, 232, 255, 0.8)",
    justifyContent: "center",
    alignItems: "center",
  },
  orderCardOuter: {
    marginTop: 18,
    borderRadius: 20,
    overflow: "hidden",
    borderWidth: 1.5,
    borderColor: "rgba(226, 232, 240, 0.9)",
    backgroundColor: "rgba(255, 255, 255, 0.78)",
    elevation: 4,
    shadowColor: "#0F172A",
    shadowOpacity: 0.06,
    shadowRadius: 14,
    shadowOffset: { width: 0, height: 5 },
  },
  orderGlass: {
    paddingVertical: 20,
    paddingHorizontal: 24,
    alignItems: "center",
  },
  orderTitle: {
    fontSize: 22,
    fontWeight: "800",
    color: "#0F172A",
    letterSpacing: -0.3,
  },
  orderRestaurant: {
    fontSize: 14,
    fontWeight: "600",
    color: "#7E22CE",
    marginTop: 4,
  },
  amountRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "center",
    marginTop: 10,
    marginBottom: 14,
  },
  currencySymbol: {
    fontSize: 22,
    fontWeight: "800",
    color: "#0F172A",
    marginTop: 6,
    marginRight: 3,
  },
  amountText: {
    fontSize: 44,
    fontWeight: "900",
    color: "#0F172A",
    letterSpacing: -1,
  },
  itemsList: {
    alignSelf: "stretch",
    paddingHorizontal: 18,
    gap: 10,
  },
  emptyItemsWrap: {
    gap: 8,
  },
  bulletRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
  },
  bulletDot: {
    width: 6,
    height: 6,
    borderRadius: 3,
    backgroundColor: "#0F172A",
  },
  bulletDotMuted: {
    width: 6,
    height: 6,
    borderRadius: 3,
    backgroundColor: "#94A3B8",
  },
  bulletText: {
    fontSize: 17,
    fontWeight: "600",
    color: "#1E293B",
  },
  bulletTextMuted: {
    fontSize: 15,
    fontWeight: "500",
    color: "#64748B",
  },
  confirmWrap: {
    alignItems: "center",
    marginTop: 18,
  },
  confirmPressable: {
    borderRadius: 16,
    overflow: "hidden",
    elevation: 6,
    shadowColor: "#A21CAF",
    shadowOpacity: 0.35,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: 5 },
  },
  confirmGradient: {
    paddingHorizontal: 36,
    paddingVertical: 14,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: "rgba(255, 255, 255, 0.45)",
    alignItems: "center",
    justifyContent: "center",
    minWidth: 148,
    overflow: "hidden",
  },
  confirmShimmer: {
    position: "absolute",
    top: -30,
    bottom: -30,
    left: 0,
    width: 64,
  },
  confirmText: {
    color: "#FFFFFF",
    fontSize: 18,
    fontWeight: "700",
    letterSpacing: 0.3,
  },
});