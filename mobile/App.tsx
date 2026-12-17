import React, { useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Animated,
  Easing,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import * as SecureStore from "expo-secure-store";
import LoginScreen from "./screens/LoginScreen";
import HomeScreen from "./screens/HomeScreen";
import OrderTrackingScreen, { ActiveOrder } from "./screens/OrderTrackingScreen";
import { API_BASE_URL } from "./constants/config";

// Keep false for live Swiggy login + backend calls over Tailscale
const PREVIEW_HOME_UI = false;

export default function App(): React.JSX.Element {
  const [checking, setChecking] = useState<boolean>(!PREVIEW_HOME_UI);
  const [activeUser, setActiveUser] = useState<string | null>(
    PREVIEW_HOME_UI ? "madhuravel" : null
  );
  const [activeOrder, setActiveOrder] = useState<ActiveOrder | null>(null);

  const fadeAnim = useRef<Animated.Value>(new Animated.Value(1)).current;

  const runFadeIn = (): void => {
    fadeAnim.setValue(0);
    Animated.timing(fadeAnim, {
      toValue: 1,
      duration: 320,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    }).start();
  };

  useEffect((): void => {
    if (PREVIEW_HOME_UI) return;

    const checkSavedSession = async (): Promise<void> => {
      try {
        const savedUser = await SecureStore.getItemAsync("aura_dine_user_id");
        if (savedUser) {
          const res = await fetch(
            `${API_BASE_URL}/auth/status?user_id=${encodeURIComponent(savedUser)}`
          );
          if (res.ok) {
            const data = await res.json();
            if (data.authenticated) {
              setActiveUser(savedUser);
            }
          }
        }
      } catch {
        // Backend offline or first launch — fall back to LoginScreen
      } finally {
        setChecking(false);
        runFadeIn();
      }
    };

    void checkSavedSession();
  }, []);

  const handleLoginSuccess = (userId: string): void => {
    setActiveOrder(null);
    setActiveUser(userId);
    runFadeIn();
  };

  const handleSwitchAccount = (): void => {
    const clearAndSwitch = async (): Promise<void> => {
      try {
        await SecureStore.deleteItemAsync("aura_dine_user_id");
      } catch {
        // Ignore storage errors
      }
      setActiveOrder(null);
      setActiveUser(null);
      runFadeIn();
    };

    void clearAndSwitch();
  };

  const handleOrderPlaced = (order: ActiveOrder): void => {
    setActiveOrder(order);
    runFadeIn();
  };

  const handleBackToHome = (): void => {
    setActiveOrder(null);
    runFadeIn();
  };

  const renderScreen = (): React.JSX.Element => {
    if (!activeUser) {
      return <LoginScreen onLoginSuccess={handleLoginSuccess} />;
    }
    if (activeOrder) {
      return (
        <OrderTrackingScreen
          userId={activeUser}
          initialOrder={activeOrder}
          onBackToHome={handleBackToHome}
        />
      );
    }
    return (
      <HomeScreen
        userId={activeUser}
        onSwitchAccount={handleSwitchAccount}
        onOrderPlaced={handleOrderPlaced}
      />
    );
  };

  return (
    <SafeAreaProvider>
      {checking ? (
        <SafeAreaView style={styles.loadingScreen}>
          <View style={styles.loadingBox}>
            <ActivityIndicator size="large" color="#A21CAF" />
            <Text style={styles.loadingText}>Starting Aura Dine...</Text>
          </View>
        </SafeAreaView>
      ) : (
        <Animated.View style={[styles.flex, { opacity: fadeAnim }]}>
          {renderScreen()}
        </Animated.View>
      )}
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  flex: {
    flex: 1,
  },
  loadingScreen: {
    flex: 1,
    backgroundColor: "#FDFCFE",
    justifyContent: "center",
    alignItems: "center",
  },
  loadingBox: {
    alignItems: "center",
    gap: 12,
  },
  loadingText: {
    fontSize: 16,
    fontWeight: "600",
    color: "#64748B",
  },
});