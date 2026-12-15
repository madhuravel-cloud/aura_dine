import React, { useState } from "react";
import { Alert, Pressable, StyleSheet, Text } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import LoginScreen from "./screens/LoginScreen";

export default function App(): React.JSX.Element {
  const [activeUser, setActiveUser] = useState<string | null>(null);

  if (!activeUser) {
    return (
      <SafeAreaProvider>
        <LoginScreen
          onLoginSuccess={(userId: string): void => {
            setActiveUser(userId);
            Alert.alert("Logged In", `Connected as ${userId}`);
          }}
        />
      </SafeAreaProvider>
    );
  }

  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.center}>
        <Text style={styles.title}>Connected as {activeUser}</Text>
        <Pressable
          style={styles.btn}
          onPress={(): void => setActiveUser(null)}
        >
          <Text style={styles.btnText}>Back to Login</Text>
        </Pressable>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  center: {
    flex: 1,
    backgroundColor: "#FFF7F0",
    justifyContent: "center",
    alignItems: "center",
    padding: 24,
  },
  title: {
    fontSize: 26,
    fontWeight: "800",
    color: "#1B1B1B",
    marginBottom: 20,
  },
  btn: {
    backgroundColor: "#FC8019",
    paddingHorizontal: 22,
    paddingVertical: 14,
    borderRadius: 14,
  },
  btnText: {
    color: "#FFFFFF",
    fontSize: 18,
    fontWeight: "700",
  },
});