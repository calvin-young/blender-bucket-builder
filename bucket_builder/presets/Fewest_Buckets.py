import bpy
st = bpy.context.scene.bucket_builder
st.pack_quality = 0
st.pack_max_density = 20.0
st.pack_preset = 'OVERNIGHT'
st.pack_effort = 'STANDARD'
st.pack_minutes = 3.0
st.pack_overflow = True
