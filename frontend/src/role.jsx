import { createContext, useContext } from "react";

export const ROLES = [
  { value: "viewer", label: "Viewer" },
  { value: "authorised_personnel", label: "Authorised Personnel" },
];

export const DEFAULT_ROLE = "viewer";

export const RoleContext = createContext({
  role: DEFAULT_ROLE,
  setRole: () => {},
  authorised: false,
});

export function useRole() {
  return useContext(RoleContext);
}
