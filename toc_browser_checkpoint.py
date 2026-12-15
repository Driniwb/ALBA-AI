"""Browser-local checkpoint bridge. No external scripts or database."""
import hashlib
import streamlit as st

JS = """
export default function({parentElement, data, setStateValue}) {
    const node = parentElement.querySelector("#alba-checkpoint");
    if (!node || !data || node.dataset.command === data.command) return;
    node.dataset.command = data.command;
    let result = {command:data.command, ok:false, value:null};
    try {
        const name = "alba:toc:project:v1:" + data.identity;
        if (data.operation === "read") {
            const value = window.localStorage.getItem(name);
            result.value = value === null ? null : value;
        } else if (data.operation === "write") {
            window.localStorage.setItem(name, data.value);
            // Acknowledge only after the synchronous storage operation.
            if (window.localStorage.getItem(name) !== data.value) throw Error("storage");
        } else {
            throw Error("operation");
        }
        result.ok = true;
    } catch (_) {
        result.ok = false;
    }
    setStateValue("response", result);
}
"""

def browser_checkpoint(identity,raw=None):
    """Return None until the current read/write receives a browser acknowledgement."""
    operation="read" if raw is None else "write"
    digest=hashlib.sha256(raw.encode()).hexdigest() if raw is not None else ""
    command=operation+":"+identity+":"+digest
    if not hasattr(st.components,"v2"):
        return {"command":command,"ok":False,"value":None}
    component=st.components.v2.component("alba_toc_checkpoint_v1",
        html='<span id="alba-checkpoint" hidden></span>',js=JS)
    result=component(key="alba_checkpoint_"+identity[:24],
        data={"identity":identity,"operation":operation,"command":command,"value":raw},
        on_response_change=lambda:None)
    response=result.get("response")
    return response if isinstance(response,dict) and response.get("command")==command else None
