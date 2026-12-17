"use client";

import { useEffect, useState } from "react";
import { api, currentUser, type User } from "@/lib/api";

type Account = User & { user_id: string };

export default function ProfilePage() {
  const [message, setMessage] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");

  useEffect(() => {
    const user = currentUser();
    setName(user?.name || "");
    setEmail(user?.email || "");
  }, []);

  function remember(user: User) {
    const previous = currentUser();
    localStorage.setItem(
      "sports_user",
      JSON.stringify({ ...previous, ...user }),
    );
    window.dispatchEvent(new Event("sports-user"));
  }

  function saveProfile() {
    setMessage("");
    api<Account>("/api/v1/account", {
      method: "PATCH",
      body: JSON.stringify({ name, email }),
    })
      .then((user) => {
        setName(user.name);
        setEmail(user.email);
        remember(user);
        setMessage("Profile saved.");
      })
      .catch((exc: Error) => setMessage(exc.message));
  }

  function savePassword() {
    setMessage("");
    api("/api/v1/account/password", {
      method: "POST",
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    })
      .then(() => {
        setCurrentPassword("");
        setNewPassword("");
        setMessage("Password updated.");
      })
      .catch((exc: Error) => setMessage(exc.message));
  }

  return (
    <div className="flex flex-col gap-4 max-w-3xl">
      <h1 className="text-3xl font-semibold">Profile</h1>
      <section className="bg-white border rounded p-4 flex flex-col gap-3">
        {message && <p className="text-sm">{message}</p>}
        <label className="text-sm flex flex-col gap-1">
          Name
          <input
            className="border rounded px-3 py-2"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </label>
        <label className="text-sm flex flex-col gap-1">
          Email
          <input
            className="border rounded px-3 py-2"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </label>
        <button
          className="bg-pine text-white rounded px-3 py-2 self-start"
          onClick={saveProfile}
        >
          Save profile
        </button>
        <label className="text-sm flex flex-col gap-1">
          Current password
          <input
            type="password"
            className="border rounded px-3 py-2"
            value={currentPassword}
            onChange={(event) => setCurrentPassword(event.target.value)}
          />
        </label>
        <label className="text-sm flex flex-col gap-1">
          New password
          <input
            type="password"
            className="border rounded px-3 py-2"
            value={newPassword}
            onChange={(event) => setNewPassword(event.target.value)}
          />
        </label>
        <button
          className="border rounded px-3 py-2 self-start"
          onClick={savePassword}
        >
          Change password
        </button>
      </section>
    </div>
  );
}
