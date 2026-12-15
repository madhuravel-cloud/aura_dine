import React, { useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Alert,
  Animated,
  Easing,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  useWindowDimensions,
  View,
} from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import * as SecureStore from "expo-secure-store";
import { WebView, WebViewNavigation } from "react-native-webview";
import { API_BASE_URL } from "../constants/config";

interface LoginScreenProps {
  onLoginSuccess: (userId: string) => void;
}

function parseQueryParams(url: string): Record<string, string> {
  const queryIndex = url.indexOf("?");
  if (queryIndex === -1) return {};
  const query = url.slice(queryIndex + 1).split("#")[0];
  const params: Record<string, string> = {};
  for (const part of query.split("&")) {
    const [rawKey, rawVal = ""] = part.split("=");
    if (rawKey) {
      params[decodeURIComponent(rawKey)] = decodeURIComponent(rawVal);
    }
  }
  return params;
}

export default function LoginScreen({
  onLoginSuccess,
}: LoginScreenProps): React.JSX.Element {
  const { height: screenHeight } = useWindowDimensions();

  const [userId, setUserId] = useState<string>("madhuravel");
  const [inputFocused, setInputFocused] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(false);
  const [statusText, setStatusText] = useState<string>("");

  const [modalVisible, setModalVisible] = useState<boolean>(false);
  const [authUrl, setAuthUrl] = useState<string | null>(null);
  const [redirectPrefix, setRedirectPrefix] = useState<string>(
    "http://localhost:8000/callback"
  );

  const handledRef = useRef<boolean>(false);

  // Entrance animations
  const headerOpacity = useRef(new Animated.Value(0)).current;
  const headerTranslateY = useRef(new Animated.Value(20)).current;
  const cardOpacity = useRef(new Animated.Value(0)).current;
  const cardTranslateY = useRef(new Animated.Value(32)).current;

  // Breathing Aura pulse
  const pulseScale = useRef(new Animated.Value(1)).current;
  const pulseOpacity = useRef(new Animated.Value(0.35)).current;

  // Tactile button spring
  const btnScale = useRef(new Animated.Value(1)).current;

  // Smooth bottom-sheet modal animations
  const backdropOpacity = useRef(new Animated.Value(0)).current;
  const sheetTranslateY = useRef(new Animated.Value(screenHeight)).current;

  useEffect((): (() => void) => {
    Animated.stagger(110, [
      Animated.parallel([
        Animated.timing(headerOpacity, {
          toValue: 1,
          duration: 450,
          easing: Easing.out(Easing.cubic),
          useNativeDriver: true,
        }),
        Animated.spring(headerTranslateY, {
          toValue: 0,
          damping: 18,
          stiffness: 140,
          useNativeDriver: true,
        }),
      ]),
      Animated.parallel([
        Animated.timing(cardOpacity, {
          toValue: 1,
          duration: 500,
          easing: Easing.out(Easing.cubic),
          useNativeDriver: true,
        }),
        Animated.spring(cardTranslateY, {
          toValue: 0,
          damping: 18,
          stiffness: 130,
          useNativeDriver: true,
        }),
      ]),
    ]).start();

    const auraLoop = Animated.loop(
      Animated.sequence([
        Animated.parallel([
          Animated.timing(pulseScale, {
            toValue: 1.38,
            duration: 1800,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
          Animated.timing(pulseOpacity, {
            toValue: 0.08,
            duration: 1800,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
        ]),
        Animated.parallel([
          Animated.timing(pulseScale, {
            toValue: 1,
            duration: 1800,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
          Animated.timing(pulseOpacity, {
            toValue: 0.35,
            duration: 1800,
            easing: Easing.inOut(Easing.sin),
            useNativeDriver: true,
          }),
        ]),
      ])
    );

    auraLoop.start();
    return (): void => auraLoop.stop();
  }, [
    cardOpacity,
    cardTranslateY,
    headerOpacity,
    headerTranslateY,
    pulseOpacity,
    pulseScale,
  ]);

  const openAuthSheet = (url: string): void => {
    setAuthUrl(url);
    setModalVisible(true);
    sheetTranslateY.setValue(screenHeight);
    backdropOpacity.setValue(0);

    Animated.parallel([
      Animated.timing(backdropOpacity, {
        toValue: 1,
        duration: 240,
        easing: Easing.out(Easing.quad),
        useNativeDriver: true,
      }),
      Animated.spring(sheetTranslateY, {
        toValue: 0,
        damping: 22,
        stiffness: 200,
        mass: 0.9,
        useNativeDriver: true,
      }),
    ]).start();
  };

  const closeAuthSheet = (onClosed?: () => void): void => {
    setAuthUrl(null);

    Animated.parallel([
      Animated.timing(backdropOpacity, {
        toValue: 0,
        duration: 200,
        easing: Easing.in(Easing.quad),
        useNativeDriver: true,
      }),
      Animated.timing(sheetTranslateY, {
        toValue: screenHeight,
        duration: 220,
        easing: Easing.in(Easing.cubic),
        useNativeDriver: true,
      }),
    ]).start((): void => {
      setModalVisible(false);
      if (onClosed) {
        onClosed();
      }
    });
  };

  const handlePressIn = (): void => {
    Animated.spring(btnScale, {
      toValue: 0.96,
      damping: 15,
      stiffness: 300,
      useNativeDriver: true,
    }).start();
  };

  const handlePressOut = (): void => {
    Animated.spring(btnScale, {
      toValue: 1,
      damping: 14,
      stiffness: 260,
      useNativeDriver: true,
    }).start();
  };

  const handleStartLogin = async (): Promise<void> => {
    const cleanId = userId.trim().toLowerCase();
    if (!cleanId) {
      Alert.alert(
        "Enter a name",
        "Type a profile name like madhuravel or friend."
      );
      return;
    }

    setLoading(true);
    setStatusText("Opening Swiggy login...");
    handledRef.current = false;

    try {
      const res = await fetch(`${API_BASE_URL}/auth/start`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: cleanId }),
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Could not start Swiggy login");
      }

      setRedirectPrefix(data.redirect_uri);
      openAuthSheet(data.auth_url);
    } catch (err: unknown) {
      const message =
        err instanceof Error
          ? err.message
          : "Could not reach your PC backend. Check Tailscale and uvicorn.";
      Alert.alert("Connection Error", message);
    } finally {
      setLoading(false);
      setStatusText("");
    }
  };

  const finishAuth = (url: string): void => {
    if (handledRef.current) return;
    handledRef.current = true;

    setLoading(true);
    setStatusText("Finishing Swiggy sign-in...");

    closeAuthSheet(async (): Promise<void> => {
      try {
        const params = parseQueryParams(url);
        if (params.error) {
          throw new Error(`Swiggy login cancelled: ${params.error}`);
        }
        if (!params.code || !params.state) {
          throw new Error("Missing authorization code from Swiggy.");
        }

        const res = await fetch(`${API_BASE_URL}/auth/complete`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code: params.code, state: params.state }),
        });

        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Token exchange failed");
        }

        await SecureStore.setItemAsync("aura_dine_user_id", data.user_id);
        onLoginSuccess(data.user_id);
      } catch (err: unknown) {
        const message =
          err instanceof Error ? err.message : "Please try logging in again.";
        Alert.alert("Login Failed", message);
      } finally {
        setLoading(false);
        setStatusText("");
      }
    });
  };

  const handleInterceptUrl = (url: string): boolean => {
    if (url.startsWith(redirectPrefix)) {
      finishAuth(url);
      return false;
    }
    return true;
  };

  const handleShouldStartLoad = (req: { url: string }): boolean => {
    return handleInterceptUrl(req.url);
  };

  const handleNavigationStateChange = (nav: WebViewNavigation): void => {
    if (nav.url.startsWith(redirectPrefix)) {
      finishAuth(nav.url);
    }
  };

  const renderWebLoading = (): React.JSX.Element => (
    <View style={styles.webLoading}>
      <ActivityIndicator size="large" color="#FC8019" />
      <Text style={styles.webLoadingText}>Loading Swiggy...</Text>
    </View>
  );

  return (
    <SafeAreaView style={styles.container}>
      <KeyboardAvoidingView
        style={styles.inner}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <Animated.View
          style={[
            styles.header,
            {
              opacity: headerOpacity,
              transform: [{ translateY: headerTranslateY }],
            },
          ]}
        >
          <View style={styles.auraWrapper}>
            <Animated.View
              style={[
                styles.auraRing,
                {
                  opacity: pulseOpacity,
                  transform: [{ scale: pulseScale }],
                },
              ]}
            />
            <View style={styles.logoCircle}>
              <Text style={styles.logoText}>A</Text>
            </View>
          </View>

          <Text style={styles.title}>Aura Dine</Text>
          <Text style={styles.subtitle}>Speak naturally. Eat effortlessly.</Text>
        </Animated.View>

        <Animated.View
          style={[
            styles.card,
            {
              opacity: cardOpacity,
              transform: [{ translateY: cardTranslateY }],
            },
          ]}
        >
          <Text style={styles.label}>Who is ordering?</Text>
          <TextInput
            style={[styles.input, inputFocused && styles.inputFocused]}
            value={userId}
            onChangeText={setUserId}
            onFocus={(): void => setInputFocused(true)}
            onBlur={(): void => setInputFocused(false)}
            placeholder="e.g., madhuravel or friend"
            placeholderTextColor="#999999"
            autoCapitalize="none"
            autoCorrect={false}
          />

          <Animated.View style={{ transform: [{ scale: btnScale }] }}>
            <Pressable
              style={[styles.button, loading && styles.buttonDisabled]}
              onPress={handleStartLogin}
              onPressIn={handlePressIn}
              onPressOut={handlePressOut}
              disabled={loading}
            >
              {loading ? (
                <View style={styles.loadingRow}>
                  <ActivityIndicator color="#FFFFFF" size="small" />
                  <Text style={styles.loadingText}>
                    {statusText || "Connecting..."}
                  </Text>
                </View>
              ) : (
                <Text style={styles.buttonText}>Connect Swiggy</Text>
              )}
            </Pressable>
          </Animated.View>

          <Text style={styles.note}>
            One-time phone & OTP login. Stays signed in for 30 days.
          </Text>
        </Animated.View>
      </KeyboardAvoidingView>

      <Modal
        visible={modalVisible}
        transparent
        animationType="none"
        onRequestClose={(): void => {
          handledRef.current = false;
          closeAuthSheet();
        }}
      >
        <SafeAreaProvider>
          <View style={styles.modalOverlay}>
            <Animated.View
              style={[styles.backdrop, { opacity: backdropOpacity }]}
            />

            <Animated.View
              style={[
                styles.sheet,
                {
                  height: screenHeight * 0.9,
                  transform: [{ translateY: sheetTranslateY }],
                },
              ]}
            >
              <SafeAreaView style={styles.sheetInner} edges={["bottom"]}>
                <View style={styles.handleBar} />
                <View style={styles.modalHeader}>
                  <Text style={styles.modalTitle}>Sign in to Swiggy</Text>
                  <Pressable
                    onPress={(): void => {
                      handledRef.current = false;
                      closeAuthSheet();
                    }}
                    style={styles.cancelBtn}
                  >
                    <Text style={styles.cancelText}>Close</Text>
                  </Pressable>
                </View>

                {authUrl ? (
                  <WebView
                    source={{ uri: authUrl }}
                    setSupportMultipleWindows={false}
                    onShouldStartLoadWithRequest={handleShouldStartLoad}
                    onNavigationStateChange={handleNavigationStateChange}
                    startInLoadingState
                    renderLoading={renderWebLoading}
                  />
                ) : (
                  <View style={styles.webLoading}>
                    <ActivityIndicator size="large" color="#FC8019" />
                  </View>
                )}
              </SafeAreaView>
            </Animated.View>
          </View>
        </SafeAreaProvider>
      </Modal>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: "#FFF7F0",
  },
  inner: {
    flex: 1,
    justifyContent: "center",
    paddingHorizontal: 24,
  },
  header: {
    alignItems: "center",
    marginBottom: 28,
  },
  auraWrapper: {
    width: 96,
    height: 96,
    justifyContent: "center",
    alignItems: "center",
    marginBottom: 14,
  },
  auraRing: {
    position: "absolute",
    width: 84,
    height: 84,
    borderRadius: 42,
    backgroundColor: "#FC8019",
  },
  logoCircle: {
    width: 68,
    height: 68,
    borderRadius: 34,
    backgroundColor: "#FC8019",
    justifyContent: "center",
    alignItems: "center",
    elevation: 6,
    shadowColor: "#FC8019",
    shadowOpacity: 0.35,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: 6 },
  },
  logoText: {
    color: "#FFFFFF",
    fontSize: 32,
    fontWeight: "900",
  },
  title: {
    fontSize: 36,
    fontWeight: "800",
    color: "#1B1B1B",
    letterSpacing: -0.5,
  },
  subtitle: {
    fontSize: 17,
    color: "#666666",
    marginTop: 6,
  },
  card: {
    backgroundColor: "#FFFFFF",
    borderRadius: 24,
    padding: 26,
    elevation: 6,
    shadowColor: "#1B1B1B",
    shadowOpacity: 0.08,
    shadowRadius: 18,
    shadowOffset: { width: 0, height: 8 },
  },
  label: {
    fontSize: 18,
    fontWeight: "700",
    color: "#222222",
    marginBottom: 10,
  },
  input: {
    borderWidth: 2,
    borderColor: "#E6E6E6",
    backgroundColor: "#FAFAFA",
    borderRadius: 16,
    paddingHorizontal: 18,
    paddingVertical: 15,
    fontSize: 20,
    color: "#111111",
    marginBottom: 22,
  },
  inputFocused: {
    borderColor: "#FC8019",
    backgroundColor: "#FFFFFF",
  },
  button: {
    backgroundColor: "#FC8019",
    borderRadius: 18,
    paddingVertical: 18,
    alignItems: "center",
    justifyContent: "center",
    elevation: 4,
    shadowColor: "#FC8019",
    shadowOpacity: 0.3,
    shadowRadius: 10,
    shadowOffset: { width: 0, height: 5 },
  },
  buttonDisabled: {
    opacity: 0.75,
  },
  buttonText: {
    color: "#FFFFFF",
    fontSize: 21,
    fontWeight: "800",
    letterSpacing: 0.2,
  },
  loadingRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
  },
  loadingText: {
    color: "#FFFFFF",
    fontSize: 18,
    fontWeight: "700",
  },
  note: {
    marginTop: 18,
    fontSize: 14,
    color: "#777777",
    textAlign: "center",
    lineHeight: 20,
  },
  modalOverlay: {
    flex: 1,
    justifyContent: "flex-end",
  },
  backdrop: {
    position: "absolute",
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    backgroundColor: "rgba(0, 0, 0, 0.48)",
  },
  sheet: {
    backgroundColor: "#FFFFFF",
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    overflow: "hidden",
    elevation: 16,
  },
  sheetInner: {
    flex: 1,
  },
  handleBar: {
    width: 44,
    height: 5,
    borderRadius: 3,
    backgroundColor: "#DDDDDD",
    alignSelf: "center",
    marginTop: 10,
    marginBottom: 4,
  },
  modalHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingHorizontal: 20,
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: "#F0F0F0",
  },
  modalTitle: {
    fontSize: 19,
    fontWeight: "700",
    color: "#1B1B1B",
  },
  cancelBtn: {
    paddingHorizontal: 14,
    paddingVertical: 6,
    borderRadius: 10,
    backgroundColor: "#FFF0EE",
  },
  cancelText: {
    fontSize: 15,
    fontWeight: "700",
    color: "#D93025",
  },
  webLoading: {
    position: "absolute",
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    justifyContent: "center",
    alignItems: "center",
    backgroundColor: "#FFFFFF",
    gap: 12,
  },
  webLoadingText: {
    fontSize: 16,
    color: "#666666",
    fontWeight: "500",
  },
});