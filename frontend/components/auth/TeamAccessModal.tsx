"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Loader2, Trash2, UserPlus, Users, X } from "lucide-react";
import {
  AuthUser,
  ProjectItem,
  ProjectMemberItem,
  UserRole,
  assignProjectMember,
  createUser,
  fetchProjectMembers,
  fetchUsers,
  removeProjectMember,
} from "@/lib/api";

interface TeamAccessModalProps {
  isOpen: boolean;
  onClose: () => void;
  currentUser: AuthUser | null;
  selectedProject: ProjectItem | null;
}

const ALL_ROLES: UserRole[] = ["ADMIN", "ARCHITECT", "DEVELOPER", "VIEWER"];
const MEMBER_ROLES: UserRole[] = ["ARCHITECT", "DEVELOPER", "VIEWER"];

export const TeamAccessModal: React.FC<TeamAccessModalProps> = ({
  isOpen,
  onClose,
  currentUser,
  selectedProject,
}) => {
  const isAdmin = currentUser?.role === "ADMIN";
  const [activeTab, setActiveTab] = useState<"members" | "users">(
    selectedProject ? "members" : "users"
  );

  const [users, setUsers] = useState<AuthUser[]>([]);
  const [members, setMembers] = useState<ProjectMemberItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Assign member form state
  const [selectedUserId, setSelectedUserId] = useState("");
  const [memberRole, setMemberRole] = useState<UserRole>("DEVELOPER");
  const [assigning, setAssigning] = useState(false);

  // Create user form state (ADMIN only)
  const [newUsername, setNewUsername] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRole, setNewRole] = useState<UserRole>("DEVELOPER");
  const [creatingUser, setCreatingUser] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [userList, memberList] = await Promise.all([
        fetchUsers(),
        selectedProject?.id ? fetchProjectMembers(selectedProject.id) : Promise.resolve([]),
      ]);
      setUsers(userList);
      setMembers(memberList);
      if (userList.length > 0) {
        setSelectedUserId((prev) => prev || userList[0].id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load team data.");
    } finally {
      setLoading(false);
    }
  }, [selectedProject]);

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (cancelled) return;
      setSuccessMsg(null);
      if (!selectedProject && isAdmin) {
        setActiveTab("users");
      }
      void loadData();
    });
    return () => {
      cancelled = true;
    };
  }, [isOpen, isAdmin, selectedProject, loadData]);

  if (!isOpen) return null;

  const handleAssignMember = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProject?.id || !selectedUserId) return;
    setAssigning(true);
    setError(null);
    setSuccessMsg(null);
    try {
      await assignProjectMember(selectedProject.id, selectedUserId, memberRole);
      setSuccessMsg("Project member role saved.");
      await loadData();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to assign member.");
    } finally {
      setAssigning(false);
    }
  };

  const handleRemoveMember = async (userId: string) => {
    if (!selectedProject?.id) return;
    setError(null);
    setSuccessMsg(null);
    try {
      await removeProjectMember(selectedProject.id, userId);
      setMembers((prev) => prev.filter((m) => m.user_id !== userId));
      setSuccessMsg("Member removed from project.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to remove member.");
    }
  };

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreatingUser(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const created = await createUser({
        username: newUsername,
        email: newEmail,
        password: newPassword,
        role: newRole,
      });
      setUsers((prev) => [...prev, created].sort((a, b) => a.username.localeCompare(b.username)));
      setNewUsername("");
      setNewEmail("");
      setNewPassword("");
      setNewRole("DEVELOPER");
      setSuccessMsg(`User "${created.username}" (${created.role}) created.`);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create user.");
    } finally {
      setCreatingUser(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4"
      onClick={onClose}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-2xl bg-[#121317] border border-white/[0.1] rounded-2xl shadow-2xl overflow-hidden flex flex-col max-h-[85vh]"
      >
        {/* Header */}
        <div className="px-5 py-4 border-b border-white/[0.07] flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-lg bg-white/[0.06] border border-white/[0.09] flex items-center justify-center text-zinc-200">
              <Users className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-zinc-100 font-medium text-[14px]">Team &amp; Access Control</h3>
              <p className="text-zinc-500 text-[11px]">
                Manage platform users and project-level RBAC assignments
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-zinc-500 hover:text-zinc-100 p-1 rounded-lg hover:bg-white/[0.06] transition cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="px-5 pt-2 border-b border-white/[0.07] flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => setActiveTab("members")}
            className={`px-3 py-2 text-[12px] border-b-2 transition cursor-pointer ${
              activeTab === "members"
                ? "border-zinc-100 text-zinc-100 font-medium"
                : "border-transparent text-zinc-500 hover:text-zinc-200"
            }`}
          >
            Project Members {selectedProject ? `(${selectedProject.name})` : ""}
          </button>
          {isAdmin && (
            <button
              type="button"
              onClick={() => setActiveTab("users")}
              className={`px-3 py-2 text-[12px] border-b-2 transition cursor-pointer ${
                activeTab === "users"
                  ? "border-zinc-100 text-zinc-100 font-medium"
                  : "border-transparent text-zinc-500 hover:text-zinc-200"
              }`}
            >
              Platform Users ({users.length})
            </button>
          )}
        </div>

        {/* Body */}
        <div className="p-5 overflow-y-auto space-y-4 flex-1">
          {error && (
            <div
              role="alert"
              className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-300 text-[12px]"
            >
              {error}
            </div>
          )}
          {successMsg && (
            <div className="p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-[12px]">
              {successMsg}
            </div>
          )}

          {loading ? (
            <div className="py-8 flex items-center justify-center gap-2 text-zinc-400 text-[12.5px]">
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>Loading team access...</span>
            </div>
          ) : activeTab === "members" ? (
            !selectedProject ? (
              <div className="p-6 text-center text-zinc-500 text-[12.5px] border border-dashed border-white/[0.08] rounded-xl">
                Select a project first to assign Developers, Architects, or Viewers.
              </div>
            ) : (
              <div className="space-y-4">
                <form
                  onSubmit={handleAssignMember}
                  className="p-3.5 rounded-xl bg-[#0d0e11] border border-white/[0.08] space-y-3"
                >
                  <div className="text-[11.5px] font-medium text-zinc-300">
                    Assign User to &ldquo;{selectedProject.name}&rdquo;
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                    <select
                      value={selectedUserId}
                      onChange={(e) => setSelectedUserId(e.target.value)}
                      className="sm:col-span-1 bg-[#121317] [color-scheme:dark] border border-white/[0.1] rounded-lg px-2.5 py-2 text-[12.5px] text-zinc-100 focus:outline-none focus:border-zinc-400"
                    >
                      {users.map((u) => (
                        <option key={u.id} value={u.id}>
                          {u.username} ({u.role})
                        </option>
                      ))}
                    </select>
                    <select
                      value={memberRole}
                      onChange={(e) => setMemberRole(e.target.value as UserRole)}
                      className="bg-[#121317] [color-scheme:dark] border border-white/[0.1] rounded-lg px-2.5 py-2 text-[12.5px] text-zinc-100 focus:outline-none focus:border-zinc-400"
                    >
                      {MEMBER_ROLES.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </select>
                    <button
                      type="submit"
                      disabled={assigning || users.length === 0}
                      className="px-3 py-2 rounded-lg bg-zinc-100 hover:bg-white text-zinc-950 font-medium text-[12px] flex items-center justify-center gap-1.5 transition disabled:opacity-50 cursor-pointer"
                    >
                      {assigning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <UserPlus className="h-3.5 w-3.5" />}
                      <span>Assign</span>
                    </button>
                  </div>
                </form>

                <div className="space-y-1.5">
                  <div className="text-[11px] uppercase tracking-wider text-zinc-500 font-medium">
                    Assigned Members ({members.length})
                  </div>
                  {members.length === 0 ? (
                    <div className="p-4 text-center text-zinc-500 text-[12px] border border-dashed border-white/[0.08] rounded-xl">
                      No explicit members assigned yet (project owner &amp; admins always have access).
                    </div>
                  ) : (
                    members.map((m) => (
                      <div
                        key={m.user_id}
                        className="px-3 py-2 rounded-lg bg-[#0d0e11] border border-white/[0.06] flex items-center justify-between"
                      >
                        <div className="min-w-0">
                          <div className="text-[12.5px] text-zinc-100 font-medium truncate">
                            {m.username}
                          </div>
                          <div className="text-[11px] text-zinc-500 truncate">{m.email}</div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <span className="px-2 py-0.5 rounded bg-white/[0.07] text-zinc-300 font-mono text-[10.5px]">
                            {m.role}
                          </span>
                          <button
                            type="button"
                            onClick={() => void handleRemoveMember(m.user_id)}
                            title={`Remove ${m.username}`}
                            className="p-1 rounded text-zinc-500 hover:text-rose-400 hover:bg-white/[0.06] transition cursor-pointer"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            )
          ) : (
            <div className="space-y-4">
              <form
                onSubmit={handleCreateUser}
                className="p-3.5 rounded-xl bg-[#0d0e11] border border-white/[0.08] space-y-3"
              >
                <div className="text-[11.5px] font-medium text-zinc-300">Create New User</div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <input
                    type="text"
                    required
                    minLength={3}
                    value={newUsername}
                    onChange={(e) => setNewUsername(e.target.value)}
                    placeholder="Username (e.g. dev1)"
                    className="bg-[#121317] [color-scheme:dark] border border-white/[0.1] rounded-lg px-3 py-2 text-[12.5px] text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-zinc-400"
                  />
                  <input
                    type="email"
                    required
                    value={newEmail}
                    onChange={(e) => setNewEmail(e.target.value)}
                    placeholder="Email (e.g. dev1@company.com)"
                    className="bg-[#121317] [color-scheme:dark] border border-white/[0.1] rounded-lg px-3 py-2 text-[12.5px] text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-zinc-400"
                  />
                  <input
                    type="password"
                    required
                    minLength={8}
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="Password (min 8 chars)"
                    className="bg-[#121317] [color-scheme:dark] border border-white/[0.1] rounded-lg px-3 py-2 text-[12.5px] text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-zinc-400"
                  />
                  <select
                    value={newRole}
                    onChange={(e) => setNewRole(e.target.value as UserRole)}
                    className="bg-[#121317] [color-scheme:dark] border border-white/[0.1] rounded-lg px-2.5 py-2 text-[12.5px] text-zinc-100 focus:outline-none focus:border-zinc-400"
                  >
                    {ALL_ROLES.map((r) => (
                      <option key={r} value={r}>
                        {r}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex justify-end">
                  <button
                    type="submit"
                    disabled={creatingUser}
                    className="px-4 py-1.5 rounded-lg bg-zinc-100 hover:bg-white text-zinc-950 font-medium text-[12px] flex items-center gap-1.5 transition disabled:opacity-50 cursor-pointer"
                  >
                    {creatingUser ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <UserPlus className="h-3.5 w-3.5" />}
                    <span>Create User</span>
                  </button>
                </div>
              </form>

              <div className="space-y-1.5">
                <div className="text-[11px] uppercase tracking-wider text-zinc-500 font-medium">
                  All Users ({users.length})
                </div>
                {users.map((u) => (
                  <div
                    key={u.id}
                    className="px-3 py-2 rounded-lg bg-[#0d0e11] border border-white/[0.06] flex items-center justify-between"
                  >
                    <div className="min-w-0">
                      <div className="text-[12.5px] text-zinc-100 font-medium truncate">
                        {u.username}
                      </div>
                      <div className="text-[11px] text-zinc-500 truncate">{u.email}</div>
                    </div>
                    <span className="px-2 py-0.5 rounded bg-white/[0.07] text-zinc-300 font-mono text-[10.5px]">
                      {u.role}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
