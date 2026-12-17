"use client";

import { useEffect, useState } from "react";
import { api, currentUser, type User } from "@/lib/api";

type Account = User & { user_id: string };
type Person = Account;

const ROLES = ["admin", "viewer"];

type Schedule = {
  schedule_id: string;
  name: string;
  cadence: string;
  paused: number;
  cron: string;
  timezone: string;
  last_run: string;
  next_run: string;
};

const ZONES = [
  "UTC",
  "America/Los_Angeles",
  "America/New_York",
  "Europe/London",
  "Asia/Kolkata",
];

export default function SettingsPage() {
  const [items, setItems] = useState<Schedule[]>([]);
  const [drafts, setDrafts] = useState<
    Record<string, { cron: string; timezone: string }>
  >({});
  const [message, setMessage] = useState("");
  const [peopleMessage, setPeopleMessage] = useState("");
  const [role, setRole] = useState("");
  const [people, setPeople] = useState<Person[]>([]);
  const [selectedUser, setSelectedUser] = useState("");
  const [selectedRole, setSelectedRole] = useState("");
  const [newName, setNewName] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newUserPassword, setNewUserPassword] = useState("");
  const [newRole, setNewRole] = useState("admin");

  function load() {
    api<{ items: Schedule[] }>("/api/v1/schedules")
      .then((body) => {
        setItems(body.items);
        setDrafts(
          Object.fromEntries(
            body.items.map((item) => [
              item.schedule_id,
              {
                cron: item.cron || "0 6 * * *",
                timezone: item.timezone || "UTC",
              },
            ]),
          ),
        );
      })
      .catch((exc: Error) => setMessage(exc.message));
  }

  function loadPeople() {
    api<{ items: Person[] }>("/api/v1/users")
      .then((body) => {
        setPeople(body.items);
      })
      .catch((exc: Error) => setPeopleMessage(exc.message));
  }

  useEffect(() => {
    const user = currentUser();
    const nextRole = user?.role || "";
    setRole(nextRole);
    load();
    if (nextRole === "admin") loadPeople();
  }, []);

  function addUser() {
    setPeopleMessage("");
    api<Person>("/api/v1/users", {
      method: "POST",
      body: JSON.stringify({
        name: newName,
        email: newEmail,
        password: newUserPassword,
        role: newRole,
      }),
    })
      .then(() => {
        setNewName("");
        setNewEmail("");
        setNewUserPassword("");
        setNewRole("admin");
        setPeopleMessage("User added.");
        loadPeople();
      })
      .catch((exc: Error) => setPeopleMessage(exc.message));
  }

  function saveRole() {
    if (!selectedUser || !selectedRole) return;
    setPeopleMessage("");
    api(`/api/v1/users/${selectedUser}`, {
      method: "PATCH",
      body: JSON.stringify({ role: selectedRole }),
    })
      .then(() => {
        setSelectedUser("");
        setSelectedRole("");
        setPeopleMessage("Role updated.");
        loadPeople();
      })
      .catch((exc: Error) => setPeopleMessage(exc.message));
  }

  function save(item: Schedule, paused = Boolean(item.paused)) {
    const draft = drafts[item.schedule_id];
    api(`/api/v1/schedules/${item.schedule_id}`, {
      method: "PATCH",
      body: JSON.stringify({
        paused,
        cron: draft.cron,
        timezone: draft.timezone,
      }),
    })
      .then(() => {
        setMessage("Schedule saved.");
        load();
      })
      .catch((exc: Error) => setMessage(exc.message));
  }

  return (
    <div className="flex flex-col gap-4 max-w-3xl">
      <h1 className="text-3xl font-semibold">Settings</h1>
      {role === "admin" && (
        <section className="bg-white border rounded p-4 flex flex-col gap-3">
          <h2 className="text-lg font-semibold">Admins</h2>
          <ul className="flex flex-col gap-2">
            {people
              .filter((person) => person.role === "admin")
              .map((person) => (
                <li key={person.user_id}>
                  <p className="font-medium">{person.name}</p>
                  <p className="text-sm text-ink/70">{person.email}</p>
                </li>
              ))}
          </ul>
          {peopleMessage && <p className="text-sm">{peopleMessage}</p>}
          <div className="flex flex-wrap items-end gap-3 border-t pt-3">
            <label className="text-sm flex flex-col gap-1">
              User
              <select
                className="border rounded px-3 py-2 bg-white"
                value={selectedUser}
                onChange={(event) => setSelectedUser(event.target.value)}
              >
                <option value="">Select a user</option>
                {people.map((person) => (
                  <option key={person.user_id} value={person.user_id}>
                    {person.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm flex flex-col gap-1">
              Role
              <select
                className="border rounded px-3 py-2 bg-white"
                value={selectedRole}
                onChange={(event) => setSelectedRole(event.target.value)}
              >
                <option value="">Select a role</option>
                {ROLES.map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="border rounded px-3 py-2 disabled:opacity-40"
              disabled={!selectedUser || !selectedRole}
              onClick={saveRole}
            >
              Save role
            </button>
          </div>
          <details className="border-t pt-3">
            <summary className="cursor-pointer text-sm font-semibold">
              Add a user
            </summary>
            <div className="mt-3 flex flex-col gap-3">
              <label className="text-sm flex flex-col gap-1">
                Name
                <input
                  className="border rounded px-3 py-2"
                  value={newName}
                  onChange={(event) => setNewName(event.target.value)}
                />
              </label>
              <label className="text-sm flex flex-col gap-1">
                Email
                <input
                  className="border rounded px-3 py-2"
                  value={newEmail}
                  onChange={(event) => setNewEmail(event.target.value)}
                />
              </label>
              <label className="text-sm flex flex-col gap-1">
                Password
                <input
                  type="password"
                  className="border rounded px-3 py-2"
                  value={newUserPassword}
                  onChange={(event) => setNewUserPassword(event.target.value)}
                />
              </label>
              <label className="text-sm flex flex-col gap-1">
                Role
                <select
                  className="border rounded px-3 py-2 bg-white"
                  value={newRole}
                  onChange={(event) => setNewRole(event.target.value)}
                >
                  {ROLES.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              </label>
              <button
                className="bg-pine text-white rounded px-3 py-2 self-start"
                onClick={addUser}
              >
                Add user
              </button>
            </div>
          </details>
        </section>
      )}
      <details className="bg-white border rounded">
        <summary className="cursor-pointer px-4 py-3 text-lg font-semibold">
          Refresh schedule
        </summary>
        <div className="px-4 pb-4 flex flex-col gap-4">
          <p className="text-sm text-ink/70">
            Each active schedule runs <code>sports-deals --refresh</code>: known
            URLs and the last day of news, skipping pages that have not changed.
            The server started with <code>uv run sports-deals serve</code>{" "}
            checks these times every 30 seconds. Cron fields are minute, hour,
            day of month, month, weekday.
          </p>
          {message && <p>{message}</p>}
          {items.map((item) => {
            const draft = drafts[item.schedule_id] || {
              cron: item.cron,
              timezone: item.timezone,
            };
            return (
              <div
                key={item.schedule_id}
                className="bg-white border rounded p-4 flex flex-col gap-3"
              >
                <div className="flex justify-between items-start gap-4">
                  <div>
                    <p className="font-semibold">{item.name}</p>
                    <p className="text-sm text-ink/70">
                      {item.paused ? "paused" : "active"} · last{" "}
                      {item.last_run || "never"} · next{" "}
                      {item.next_run || "not set"}
                    </p>
                  </div>
                  {role === "admin" && (
                    <button
                      className="border rounded px-3 py-2"
                      onClick={() => save(item, !item.paused)}
                    >
                      {item.paused ? "Resume" : "Pause"}
                    </button>
                  )}
                </div>
                <label className="text-sm flex flex-col gap-1">
                  Cron
                  <input
                    className="border rounded px-3 py-2 font-mono"
                    value={draft.cron}
                    disabled={role !== "admin"}
                    onChange={(event) =>
                      setDrafts({
                        ...drafts,
                        [item.schedule_id]: {
                          ...draft,
                          cron: event.target.value,
                        },
                      })
                    }
                  />
                </label>
                <label className="text-sm flex flex-col gap-1">
                  Timezone
                  <select
                    className="border rounded px-3 py-2 bg-white"
                    value={draft.timezone}
                    disabled={role !== "admin"}
                    onChange={(event) =>
                      setDrafts({
                        ...drafts,
                        [item.schedule_id]: {
                          ...draft,
                          timezone: event.target.value,
                        },
                      })
                    }
                  >
                    {!ZONES.includes(draft.timezone) && (
                      <option value={draft.timezone}>{draft.timezone}</option>
                    )}
                    {ZONES.map((zone) => (
                      <option key={zone} value={zone}>
                        {zone}
                      </option>
                    ))}
                  </select>
                </label>
                {role === "admin" && (
                  <button
                    className="bg-pine text-white rounded px-3 py-2 self-start"
                    onClick={() => save(item)}
                  >
                    Save timing
                  </button>
                )}
              </div>
            );
          })}
        </div>
      </details>
    </div>
  );
}
