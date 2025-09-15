document.addEventListener('DOMContentLoaded', () => {
    // DOM Elements
    const backdrop = document.getElementById('chatbot-backdrop');
    const quickball = document.getElementById('quickball-container');
    const chatbotContainer = document.getElementById('chatbot-container');
    const closeChatbotBtn = document.getElementById('close-chatbot');
    const messagesContainer = document.getElementById('chatbot-messages');
    const form = document.getElementById('chatbot-form');
    const userInput = document.getElementById('user-input');
    const attachmentButton = document.getElementById('attachment-button');
    const evidenceInput = document.getElementById('evidence-input');
    const actionBtnContainer = document.getElementById('action-button-container');
    const filePreviewContainer = document.getElementById('file-preview-container');
    const typingIndicator = document.getElementById('typing-indicator');

    // State
    let currentBotState = 'AWAITING_GREETING';
    const sessionId = `session_${new Date().getTime()}_${Math.random().toString(36).substring(2)}`;
    let attachedFile = null;

    // --- Event Listeners ---
    quickball.addEventListener('click', openChatbot);
    closeChatbotBtn.addEventListener('click', closeChatbot);
    backdrop.addEventListener('click', closeChatbot);
    form.addEventListener('submit', handleFormSubmit);
    attachmentButton.addEventListener('click', () => evidenceInput.click());
    evidenceInput.addEventListener('change', handleFileAttach);

    // --- Core Chatbot Flow ---
    function openChatbot() {
        backdrop.classList.remove('hidden');
        quickball.classList.add('hidden');
        chatbotContainer.classList.remove('hidden');
        
        setTimeout(() => {
            chatbotContainer.classList.add('visible');
        }, 50);

        // Start conversation if it hasn't started yet
        if (messagesContainer.children.length <= 1) {
            sendMessageToServer();
        }
    }

    function closeChatbot() {
        backdrop.classList.add('hidden');
        chatbotContainer.classList.remove('visible');
        
        setTimeout(() => {
            quickball.classList.remove('hidden');
            // Don't hide the container completely, just reset for next open
            messagesContainer.innerHTML = ''; 
            messagesContainer.appendChild(typingIndicator);
            currentBotState = 'AWAITING_GREETING';
        }, 300);
    }

    function handleFormSubmit(e) {
        e.preventDefault();
        const message = userInput.value.trim();
        if (message === '' && !attachedFile) return;
        displayMessage(message, 'user');
        sendMessageToServer(message);
        userInput.value = '';
    }
    
    function handleFileAttach(e) {
        if (e.target.files.length > 0) {
            attachedFile = e.target.files[0];
            filePreviewContainer.textContent = `Attached: ${attachedFile.name}`;
            if (currentBotState === 'AWAITING_EVIDENCE') {
                 displayMessage(`File attached: ${attachedFile.name}`, 'user');
                 sendMessageToServer("file attached");
            }
        }
    }

    // --- UI Update Functions ---
    function showTypingIndicator() {
        typingIndicator.classList.add('visible');
        messagesContainer.scrollTop = messagesContainer.scrollHeight;
    }

    function hideTypingIndicator() {
        typingIndicator.classList.remove('visible');
    }

    function displayMessage(message, sender, isHtml = false) {
        const messageElement = document.createElement('div');
        messageElement.classList.add('chat-message', `${sender}-message`);
        const messageContent = document.createElement('p');
        if (isHtml) {
            messageContent.innerHTML = message.replace(/\n/g, '<br>');
        } else {
            messageContent.textContent = message;
        }
        messageElement.appendChild(messageContent);
        messagesContainer.insertBefore(messageElement, typingIndicator);
        messagesContainer.scrollTop = messagesContainer.scrollHeight;
    }

    function createActionButtons(buttons) {
        actionBtnContainer.innerHTML = '';
        buttons.forEach(btnInfo => {
            const button = document.createElement('button');
            button.textContent = btnInfo.text;
            button.classList.add('action-btn', btnInfo.class);
            button.addEventListener('click', () => {
                displayMessage(btnInfo.text, 'user');
                sendMessageToServer(btnInfo.payload);
            });
            actionBtnContainer.appendChild(button);
        });
    }
    
    function handleLocationRequest() {
        createActionButtons([{ text: '📍 Share Location', payload: 'share_location', class: 'location-btn' }]);
        const locationBtn = actionBtnContainer.querySelector('.location-btn');
        locationBtn.addEventListener('click', (e) => {
            e.preventDefault(); e.stopPropagation();
            locationBtn.textContent = 'Accessing...';
            locationBtn.disabled = true;
            navigator.geolocation.getCurrentPosition(
                position => { sendMessageToServer("location shared", position.coords.latitude, position.coords.longitude); },
                error => { 
                    const errorMsg = error.code === error.PERMISSION_DENIED ? "Location access was denied. Skipping." : "Could not get location. Skipping.";
                    displayMessage(errorMsg, 'bot', true);
                    sendMessageToServer("skip");
                }
            );
        });
    }
    
    // --- Server Communication ---
    async function sendMessageToServer(message = null, latitude = null, longitude = null) {
        const formData = new FormData();
        formData.append('session_id', sessionId);
        if(message) formData.append('message', message);
        formData.append('state', currentBotState);
        if (latitude && longitude) {
            formData.append('latitude', latitude);
            formData.append('longitude', longitude);
        }
        if (attachedFile && currentBotState === 'AWAITING_EVIDENCE') {
            formData.append('evidence', attachedFile);
            attachedFile = null;
            filePreviewContainer.textContent = '';
        }
        
        showTypingIndicator();
        userInput.disabled = true;
        actionBtnContainer.innerHTML = '';

        try {
            const response = await fetch('/chat', { method: 'POST', body: formData });
            if (!response.ok) throw new Error(`Server error: ${response.statusText}`);
            const data = await response.json();

            hideTypingIndicator();
            displayMessage(data.response, 'bot', true);
            currentBotState = data.state;

            // Handle state-specific UI
            if (currentBotState === 'AWAITING_TYPE') {
                createActionButtons([
                    { text: 'Municipality', payload: 'municipality', class: 'complaint-type-btn' },
                    { text: 'Corruption', payload: 'corruption', class: 'complaint-type-btn' },
                    { text: 'Crime', payload: 'crime', class: 'complaint-type-btn' }
                ]);
            } else if (currentBotState === 'AWAITING_DESCRIPTION' || (currentBotState === 'AWAITING_EVIDENCE' && !data.is_complete)) {
                userInput.disabled = false;
                userInput.focus();
            } else if (currentBotState === 'AWAITING_DRAFT_APPROVAL') {
                createActionButtons([
                    { text: 'Approve Draft', payload: 'yes', class: 'approve-btn' },
                    { text: 'Use Original Text', payload: 'no', class: 'reject-btn' }
                ]);
            } else if (currentBotState === 'AWAITING_LOCATION') {
                 handleLocationRequest();
            }
            
            if (data.is_complete) {
                userInput.disabled = true;
                setTimeout(closeChatbot, 5000);
            }

        } catch (error) {
            console.error('Error communicating with server:', error);
            hideTypingIndicator();
            displayMessage('Sorry, a connection error occurred. Please try again.', 'bot');
            userInput.disabled = false;
        }
    }
});

